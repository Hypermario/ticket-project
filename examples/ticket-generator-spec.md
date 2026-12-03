# Ticket Generator - Functional Specification (MVP)

This document specifies the Ticket Generator, a tool that converts voluminous
.docx functional specifications into Jira-ready Epics and User Stories. It
describes the first Minimum Viable Product (MVP): one synchronous route,
upload a specification and receive the consolidated tickets. It is the
reference for the development, the acceptance tests and the audit of every
generated ticket set.

## 1. Purpose and Scope

### 1.1 Purpose

Product owners receive functional specifications as Word documents that are
often hundreds of pages long. Turning such a document into Epics and User
Stories by hand takes days and loses traceability: once the tickets are
written, nobody can say which paragraph of the specification a story came
from. The Ticket Generator automates this translation while preserving two
guarantees that a manual conversion cannot offer:

- Every part of the specification is covered: the generated tickets are
  derived from a partition of the whole table of contents, with no gap and
  no overlap.
- Every User Story is traceable: each story cites the identifier of the
  specification section it was derived from.

### 1.2 Scope of the MVP

The MVP delivers one synchronous pipeline. The user uploads a .docx file,
waits, and receives a consolidated ticket draft as a JSON document. The MVP
does not include a database, asynchronous jobs, polling, a status endpoint,
a clarification round with the user, CSV export or a live Jira connector.
Those capabilities are planned for later phases and must not be built in
the MVP. Every pipeline run is saved on disk so that a result can be
audited without running the pipeline again.

### 1.3 Actors

- Specification author: writes the functional specification as a .docx
  document with a proper heading hierarchy.
- Product owner: uploads the specification and reads the generated Epics,
  User Stories and ambiguities.
- Operator: deploys the services, configures the model gateway and audits
  saved runs.

## 2. Specification Ingestion

### 2.1 Upload and Validation

The product owner uploads exactly one file through the `spec` field of the
`POST /generate` route, as multipart form data. The system shall accept
only files whose name ends with `.docx`. Any other file, including `.pdf`,
`.txt`, `.md` and `.doc`, shall be rejected with an HTTP 422 response whose
detail names the rejected file and states that only `.docx` is accepted.
The validation shall happen before any conversion or model call, so that a
rejected file never costs model credits. The system shall compute a SHA-256
fingerprint of the uploaded bytes and use it to identify the run.

### 2.2 Conversion to Markdown

The system shall convert the .docx file to Markdown by sending it over HTTP
to a docling-serve instance. The conversion service is reached only through
its HTTP API; the docling Python library must never be a dependency of the
application. The conversion request shall ask for Markdown output. The
system shall read the Markdown from the `document.md_content` field of the
JSON response and validate that response with a pydantic model. If the
conversion service is unreachable, answers an HTTP error or returns an empty
Markdown document, the system shall retry the conversion up to two times,
then fail the request with an HTTP 502 response.

### 2.3 Section Extraction

The system shall split the converted Markdown into sections. A section is a
heading whose Markdown level is between the configured minimum and maximum
levels (two and three by default), together with all the content that
precedes the next heading of the same or higher level. Sub-headings deeper
than the maximum level stay inside their parent section. Each section shall
receive a stable identifier computed from the fingerprint of the file and
the heading path, so that converting the same file twice yields the same
identifiers. The operator can adjust the minimum and maximum levels through
environment variables because the conversion service does not preserve the
Word outline levels one-to-one. If no section is found, the system shall
fail with an explicit error naming the configured levels.

## 3. Module Planning

### 3.1 Partition of the Table of Contents

The system shall group the sections into modules. A module has an
identifier, a title, a description and a non-empty list of section
identifiers. The union of the section lists of all modules shall be exactly
the table of contents: every section shall appear in exactly one module. No
section may be missing, duplicated or unknown. This partition invariant
shall be verified by deterministic code, never by the model, before the
ticket generation starts.

### 3.2 Module Ordering and Dependencies

The planner shall order the modules so that a module that others rely on
comes first. The plan may also list directed dependencies between modules,
each with a reason. A module represents a coherent functional area of the
specification: related sections shall stay together in the same module
whenever possible.

### 3.3 Retry on Invariant Violation

When the plan violates the partition invariant, the system shall send the
error back to the planner and ask for a corrected plan, keeping the previous
conversation as context. The system shall retry at most three times. If the
invariant is still violated after the third attempt, the system shall fail
the request with an explicit error naming the missing, duplicated and
unknown sections.

## 4. Ticket Generation

### 4.1 Epic and User Story Format

For each module, a dedicated writer shall produce Epics and User Stories
from the full content of the module's sections. An Epic has a unique
reference, a title, a description, optional acceptance criteria and a list
of User Stories. A User Story has a short actionable title, a
self-contained description, a non-empty list of acceptance criteria written
in Given/When/Then form, and at least one `source_ref`. Stories may also
carry a priority and story points. The writer shall only use the sections
provided and never invent requirements beyond them. Titles, descriptions
and acceptance criteria shall be written in the language of the
specification.

### 4.2 Traceability

Every User Story shall cite at least one `source_ref` equal to the
identifier of a section of its own module. This traceability invariant
shall be verified by deterministic code after each writer run. When a story
cites an unknown identifier, the system shall send the error back to the
writer with the list of valid identifiers and ask for a corrected draft, at
most three times.

### 4.3 Concurrent Fan-out and Failure Handling

The writers of the different modules shall run concurrently, with at most
four runs in flight at the same time. Each module draft shall be saved to
disk as soon as it succeeds. A module whose writer still violates the
traceability invariant after three attempts shall be reported in the
warnings of the response and left out of the consolidation; it shall not
block the other modules. If every module fails, the system shall fail the
request.

## 5. Consolidation

### 5.1 Merge Rules

A consolidator shall merge the module drafts into one consolidated ticket
set. Redundant Epics shall be merged into one: the most precise title and
description are kept, acceptance criteria and source references are
combined, and stories are attached to the surviving Epic after removing
duplicates. Every `source_ref` of the module drafts shall be kept in the
consolidated draft. The system shall verify the traceability of every
consolidated story against the full table of contents and retry at most
three times on violation.

### 5.2 Ambiguities

When the module drafts contradict each other, or when the consolidator has
to choose between contradictory inputs, it shall record the point as an
ambiguity instead of silently deciding. Each ambiguity has a question and
a context. Ambiguities are compiled into the response for the product owner
to resolve; the MVP does not ask the user during the run.

## 6. API Contract

### 6.1 POST /generate

The route accepts a multipart request with the `spec` field and answers with
a JSON document containing: the fingerprint of the file, the list of
sections (identifier, heading, level, path and content), the list of module
identifiers, the list of failed modules, the list of warnings, the
consolidated draft (Epics with their stories, and ambiguities) and the path
of the run folder. The call is synchronous: the response is sent only when
the whole pipeline has finished.

### 6.2 GET /healthz

The health route shall answer an HTTP 200 with the status and the alias of
the generation model. It shall not call the conversion service or the model
gateway.

### 6.3 Error Responses

A clean pipeline failure (rejected file, no section found, invariant
violated after the retries, all modules failed) shall answer an HTTP 422
with the error message as detail. A failure of the conversion service shall
answer an HTTP 502. In every case the failing stage and the error message
shall be saved in the run folder.

## 7. Run Persistence and Auditing

### 7.1 Run Folder Layout

Every run shall be saved progressively under a run folder named with the
UTC timestamp and the first twelve characters of the fingerprint. The folder
contains: the request metadata (file name, fingerprint, model alias, start
time), the converted Markdown, the list of sections, the plan, one JSON file
per module draft, the final result and, when a stage fails, an error file
naming the failing stage.

### 7.2 Audit from Disk

A saved run shall be sufficient to audit, debug and replay the result
without calling the model again. The web frontend shall be able to browse
the saved runs from a read-only mount of the run folder.

## 8. Web Frontend

### 8.1 Generate Tab

The frontend shall offer a form where the product owner uploads a .docx file
and starts the generation. It shall display the resulting Epics, their User
Stories, the acceptance criteria and the ambiguities. It shall show the
warnings of the run, if any.

### 8.2 Saved Runs Tab

The frontend shall list every past run found in the run folder and let the
user open one to read its result. Results are read from disk and never
regenerated.

## 9. Non-Functional Requirements

### 9.1 Security

All host ports of the services shall be bound to the loopback address. The
API has no authentication and shall sit behind a reverse proxy or a tunnel,
never exposed on the network. The API key of the model provider shall be
stored in a gitignored environment file and never committed to the
repository.

### 9.2 Technology Constraints

The application shall be written in Python 3.12 and type-checked in strict
mode with zero errors. All inputs and outputs (model outputs, conversion
service responses, API responses) shall be validated with pydantic models.
The agents shall be built with Pydantic AI only. Model identifiers shall
never appear in the application code: the code only uses gateway aliases
(`sonnet`, `haiku`, `titan-embed`) and changing provider is a gateway
configuration change.

### 9.3 Cost Control

The generation shall never be run twice to look at a result. The system
shall retry each agent at most three times and cap the number of requests
per run. The operator shall be able to limit the number of concurrent
module writers through an environment variable.

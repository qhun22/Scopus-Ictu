# Lecturer profile self-service

Date: 2026-11-10

The authenticated lecturer may update their own academic rank, academic degree,
position, specialization, phone, date of birth, gender, ORCID and repository profile
URL through `PATCH /api/v1/lecturers/me/profile`.

The target comes exclusively from the authenticated user's `lecturer_id`. The
request schema forbids extra fields. Names, account email, staff codes, organizational
units, account roles and Scopus identities are not writable through this endpoint.

Updates require the current lecturer version, lock the target lecturer row and
write an append-only `LECTURER_PROFILE_SELF_UPDATED` audit event in the same
transaction. Snapshots include only changed fields and identify the source as
`LECTURER_SELF_EDIT`; these values are user declarations, not institutional approval.
No candidate, identity decision, source snapshot or primary-ID selection is changed.

The profile UI replaces its staff-code field with the explicitly selected,
approved primary Scopus ID. Suggested IDs and arbitrary approved IDs are never
substituted when no verified primary ID exists. The full identity list remains
on the Identity page. Incorrect protected information is reported through support.

No database schema migration is required: the editable fields and version already
exist on `lecturers`.

# Accessibility Statement

College Score ([collegescore.org](https://collegescore.org)) is an open-source project from [UW CREATE](https://create.uw.edu). This repository hosts the backend API, database migrations, and data enrichment scripts.

For the full web accessibility statement and WCAG 2.2 Level AA expectations, see [`collegescore/frontend/ACCESSIBILITY.md`](https://github.com/collegescore/frontend/blob/main/ACCESSIBILITY.md) or [collegescore.org/accessibility](https://collegescore.org/accessibility).

## Backend Accessibility Expectations

Even in a backend service, engineering choices affect accessibility for end users and contributors:

- **Plain-language error messages:** Return clear, actionable validation and API error messages that the frontend can present directly to users and screen readers (avoid opaque codes or raw stack traces).
- **Consistent, structured data:** Preserve clear labels, human-readable names, and source attribution metadata for college accessibility fields so assistive technologies can present data reliably.
- **Accessible documentation:** Follow logical Markdown heading hierarchy (one `#` H1, no skipped levels), descriptive link text, and alt text on any images in docs or PRs.

## Reporting Accessibility Barriers

- **GitHub Issue:** Open an [Accessibility Issue Report](https://github.com/collegescore/backend/issues/new?template=accessibility.yml) (or in [`collegescore/frontend`](https://github.com/collegescore/frontend/issues/new?template=accessibility.yml) for UI issues).
- **Email (no GitHub account required):** Email [jmankoff@uw.edu](mailto:jmankoff@uw.edu).

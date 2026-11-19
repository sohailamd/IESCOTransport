# AI Search

## Setup

1. Sign in as an administrator and open Settings > AI connection.
2. Enter your OpenAI API project key in the application password field, not in chat. The server can alternatively read OPENAI_API_KEY from its environment.
3. Select a compatible Responses API model available to the API project. The default is gpt-5-mini.
4. Read the data-sharing notice, select consent and Enable connected AI Search, then save.
5. Open AI Search in Workspace and submit a question. The first real search verifies credentials, quota and model availability. No live connection is implied merely by saving settings.

OpenAI API project access and billing are required. This feature does not reuse the desktop assistant's account or credentials.

## Examples

- Show Suzuki vehicles in Islamabad.
- How many vehicles are off road?
- Group vehicles by status.
- Show vehicles purchased after 2020 with a price above 1000000.
- Find vehicles that have never been inspected.
- Show auctioned vehicles since 1 January 2026.
- List vehicles with overdue manual reminders.
- What is the total purchase price of vehicles in CEO POOL?

Follow-ups use the last three search requests and plans in the signed-in session. Clear context starts a new topic. Queries can be in English or Roman Urdu.

## Data and behaviour

The fixed OpenAI HTTPS endpoint receives the question, recent search context, schema and office/status lookup choices. No result rows, photos, documents or stored personal contact details are sent by this implementation. The API request uses store=false. The application does not promise deletion or retention conditions beyond that API request flag.

The model returns a strict JSON query plan. The application validates supported fields, types, comparisons, grouping and sorting, then uses Django ORM to read non-archived vehicle records. The AI has no arbitrary SQL, filesystem, record editing or deletion capability. Counts and sums are computed locally. Lists show the first 100 matches and disclose the limit.

All filters use AND. Ambiguous requests, unsupported fields, OR conditions and requests to modify records should produce clarification/help. Inspection-due queries need a user-provided interval, because there is no standard inspection-due policy. Overdue reminders means open manual reminders; it does not include all derived document or warranty alerts. Custom field queries and accounting ledger calculations are not supported.

Stored API keys are encrypted with the application data key. Settings are administrator-only; authorized viewers and editors may run read-only searches. Connection edits are audited without recording the key. Queries have a per-user six-requests-per-minute application limit and a 45-second provider timeout. The provider may impose its own limits.

## Validation

Automated checks mock the provider; they do not bill the API. They cover encryption, hidden keys, role restrictions, query validation, local counts/totals, filtering and structured request construction. A live end-to-end call remains pending until the operator supplies and enables a valid API key.

## References

- OpenAI quickstart: https://developers.openai.com/api/docs/quickstart
- Structured outputs: https://developers.openai.com/api/docs/guides/structured-outputs
- Default model: https://developers.openai.com/api/docs/models/gpt-5-mini

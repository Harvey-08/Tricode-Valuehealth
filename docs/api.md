# API Reference

Interactive OpenAPI documentation is served at `/docs` when running the FastAPI app.

## Endpoints

### `GET /health`
Checks service and database backend readiness.
- **Response (`200 OK`)**: `{"status": "ok", "database": "connected"}`

### `GET /version`
Returns the current Git commit SHA and configured LLM model version.
- **Response (`200 OK`)**: `{"commit_sha": "abc1234", "model_version": "llama-3.1-8b-instant"}`

### `GET /policy/rules`
Returns all parsed numbered rules from `data/policy.md`.

### `POST /claims/evaluate`
Evaluates an expense claim against the policy and returns the extracted bill, decision, rule ID, and retrieved rule IDs.
- **Request Body**: `EvaluateRequest` (`claim_form`, plus `bill_text` or `bill_pdf_base64`).
- **Error Responses**: `400 Bad Request` on invalid base64, unreadable PDF, or missing both `bill_text` and `bill_pdf_base64`.

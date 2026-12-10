# Sample expected outputs

Stage 1 defines the output contract. The three requirement documents in this folder are
starter inputs; after the parsing and generation stages, matching JSON outputs will be
added here using the `TestCase` schema. A minimal valid example is shown below:

```json
{
  "tc_id": "TC-0001",
  "requirement_id": "FR-001",
  "title": "Sign in with valid credentials",
  "type": "functional",
  "preconditions": ["A registered user exists"],
  "steps": ["Submit the registered email and correct password"],
  "test_data": {"email": "user@example.com", "password": "ValidPass123"},
  "expected_result": "The user is authenticated and a session is created.",
  "priority": "High",
  "source": "algorithm"
}
```

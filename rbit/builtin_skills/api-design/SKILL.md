---
name: api-design
description: Design clean, consistent REST or RPC APIs with strict validation, pagination, idempotency, and clear error responses.
category: backend
tags: api, rest, rpc, schema, validation
mode: build
---

# API Design

Design predictable, well-typed, backward-compatible APIs.

## Principles
1. **Consistent Schemas**: Uniform naming, explicit request/response models, strict input validation.
2. **Clear Errors**: Proper HTTP/RPC status codes with structured error `{code, message, details}` — never leak stack traces.
3. **Pagination & Filtering**: Cursor or limit/offset pagination for list endpoints with safe upper bounds.
4. **Idempotency & Safety**: Safe retries on mutating endpoints where appropriate, proper auth/rate-limit hooks.

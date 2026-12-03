# AgentGuard AI Embedded SDK (`agentguard_client`)

The AgentGuard Embedded Client SDK provides AI agents and tool servers with lightweight, fail-closed integration into the AgentGuard security plane.

---

## 🔒 Security Architecture & Trust Boundary (Invariant I17)

> **Important Boundary Statement**:  
> The embedded SDK code runs directly in the host process and is fully visible to the host agent runtime.  
> Security protection does **not** rely on client-side obfuscation. True protection comes from keeping all security policies, threat modeling, anomaly analyzers, threshold logic, and Ed25519 private keys **strictly server-side within the AgentGuard Guard**.

The SDK contains:
- ❌ **No policy or hard rules logic**
- ❌ **No risk calculation or scoring algorithms**
- ❌ **No LLM or heuristic analyzers**
- ❌ **No private signing keys**

The SDK simply:
1. Canonicalizes the action to be performed and computes its SHA-256 action hash.
2. Transmits the evaluation request to the hosted Guard.
3. Retrieves the decision and an ephemeral, Ed25519-signed authorization token.

---

## 🚀 Three Deployment Modes

AgentGuard supports three deployment topologies depending on your infrastructure:

### Mode 1: Hosted API (Direct Cloud/Enterprise Guard)
The agent uses `AgentGuardClient` to call the central Guard service directly.
```python
from agentguard_client import AgentGuardClient

client = AgentGuardClient(api_key="ag_live_...", base_url="https://guard.internal.net")
decision = client.evaluate(
    agent_id="finance-agent-01",
    action="CREATE",
    target="payments_api",
    params={"amount": 5000, "customer_id": "cust_42"}
)

if decision.is_allowed:
    token = decision.auth_token
```

### Mode 2: SDK + Tool-Side Verifier
The agent acquires an Ed25519 authorization token from the Guard via the SDK. The tool or internal API server verifies the token with the Guard's public key before executing the tool call.
```python
# Tool / Resource Side (Middleware)
from agentguard_client import verify_token

# Verifier verifies token with public key only; fails closed on expiry, wrong hash, or replay
claims = verify_token(
    token=request.headers["Authorization"].replace("Bearer ", ""),
    public_key=GUARD_PUBLIC_KEY,
    expected_action_hash=current_action_hash,
)
```

### Mode 3: Self-Hosted Gateway Sidecar
In containerized/Kubernetes environments, the agent communicates with a local AgentGuard sidecar container (Gateway on `localhost:8002`). The Gateway transparently proxies calls, validates mutual headers, and coordinates confirmation with Guard.

---

## 📦 Packaging & Compiled Wheel Distribution

AgentGuard SDK is built and distributed as a compiled binary wheel using **Cython**, ensuring high performance and eliminating naked Python source code from distribution packages.

To build the compiled wheel:
```bash
python3 scripts/build_sdk_wheel.py
```
This produces a compiled `.whl` in `dist/` containing compiled `.so` extension modules with no `.py` source files.

---
doc_id: it_security
title: IT Support, VPN & Information Security Policy
department: IT
doc_type: policy
version: 2026.2
effective_date: 2026-01-10
---

# IT Support, VPN & Information Security Policy

## Incident Severity & Response SLAs
IT Service Desk classifies incidents into four priorities:
- **P1 (Critical — Company-Wide Outage)**: Production or core SSO/Email down for >50 users. Target response: **15 minutes**, resolution SLA: **4 hours**.
- **P2 (High — Department or VPN/Access Blocker)**: VPN gateway failure, Jira/GitLab lockout, or laptop unable to boot. Target response: **1 hour**, resolution SLA: **8 hours**.
- **P3 (Medium — Standard Software / Hardware Issue)**: Non-blocking tool access, IDE license renewal, monitor replacement. Target response: **4 hours**, resolution SLA: **2 business days**.
- **P4 (Low — General Inquiry / How-To)**: Password tips, feature requests. Resolution SLA: **5 business days**.

## VPN Troubleshooting Checklist
Before escalating a VPN failure as a P2 ticket, employees should verify:
1. Check live **Corporate VPN Gateway** status via AskCorp IT Status tool.
2. Confirm MFA token sync in Okta/Google Authenticator.
3. Switch from primary gateway `vpn-ap-south1` to backup gateway `vpn-eu-west1` if regional latency exceeds 200ms.
4. If the gateway is degraded or login fails after 3 attempts, raise a **P2 IT Ticket** with your employee ID and error code.

## Data Privacy, PII & AI Usage Guardrails
Employees must NEVER paste customer credit card numbers, Aadhaar/SSN identifiers, plaintext passwords, or private API keys into external public AI tools. All AskCorp prompts automatically pass through an automated **PII Redaction & Prompt Injection Safety Guardrail** before reaching any LLM provider.

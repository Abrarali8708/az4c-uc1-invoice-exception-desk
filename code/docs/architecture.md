# Architecture: agents, tools and data

```mermaid
flowchart LR
    E[Case file<br/>invoice_id] --> O

    subgraph Team
      O[Orchestrator<br/>Groq gpt-oss-120b<br/>plans which specialists run]
      V[vendor_risk<br/>5.1, 5.2]
      D[duplicate<br/>4.1]
      M[matching<br/>3.2-3.4, 6.1, 6.2]
      T[tax<br/>3.5]
      R[documents<br/>3.4, 10.1]
      C{Checker<br/>valid? agrees with policy?<br/>retry x2, else fallback}
    end

    O -->|always| V & D & M
    O -->|only if PO exists| T
    O -->|only if agreement or email| R
    V & D & M & T & R --> C
    C --> P[Decision<br/>priority 7.1, approvals 8]
    P --> MS[(mock_system/<br/>erp_payment_status.jsonl<br/>outbox/INV.md for holds)]

    subgraph Tools [Tools: the only data access]
      TL[get_invoice, get_invoice_lines, get_vendor,<br/>get_po, get_po_lines, get_grns_for_po, get_item,<br/>find_possible_duplicates, get_vendor_agreement,<br/>get_vendor_email, list_documents_for]
    end
    V & D & M & T & R -.-> TL
    TL -.-> DB[(data/ap.sqlite<br/>read-only)]
    TL -.-> DOCS[(docs/<br/>agreements, emails)]

    O & V & D & M & T & R -.->|every call| LOG[(logs/llm_calls.jsonl)]
    P -.-> TR[(traces/trace_id.json)]
```

# MIDAS Receipt Lens — EUR Reference Lock

Synthetic-only additive laboratory. This is not a checkout, executable quote, or payment certification.

## Reproduce

```sh
python3 -m unittest discover -v
python3 eur_reference.py --demo
python3 audit_reference_ledger.py
```

The existing receipt inspector and reference ledger remain unchanged. The new module and tests were transferred byte-for-byte from the isolated package (SHA-256 eur_reference.py ac944b6c4a6dea081d5390c4dfef39d907d73b720523ac85053419239b6aaeca; test_eur_reference.py ab4cfbd321c3f478e934129d3ce7613ff8f9e30923e00445e2b9b9f5ce44526d). The 9 December clean baseline checkout passed all 133 tests, reproduced the EUR demo and the existing 17,500-assertion reference ledger audit unchanged.

## Mechanism

A reference fixes integer EUR cents, exact asset identity, EUR-per-token decimal quote, quote timestamp, recipient, expected token authority where applicable, synthetic network, issue time and expiry. Quotes cannot be future dated and must be younger than 300 seconds at issuance. The reference expires no later than 120 seconds after issue or 300 seconds after the quote, whichever comes first.

The conversion uses rational arithmetic and rounds upward to the smallest token unit (SOL: lamport, 9 decimals; canonical Solana USDC: 6 decimals). The rounding premium is less than one atomic unit's value and no greater than one euro cent. Unsupported quantities and excessive rounding fail closed. The maximum EUR 1,000,000 face amount is a laboratory input limit, not a recommended transaction size.

A canonical JSON hash commits all terms to a versioned synthetic Memo. A separate SQLite store checks immutable terms, matching receipt evidence, time window, exact memo, and unique transaction/reference associations. An exact retry is idempotent even after expiry; new claims cannot bind after expiry. Claims use the unchanged original receipt inspector. The same intact private database is the boundary of the uniqueness guarantee; distinct ledgers are not synchronized.

The tests cover 4,096 deterministic arithmetic cases, each checked using three independent cross-product/exact-premium assertions, eight concurrent claims, expiry, altered terms and conflicting evidence. The demo includes SOL and USDC synthetic fixtures.

## Scope

preview permits an explicitly marked imported_unverified quote for calculations only. lock and the ledger accept synthetic data exclusively. No authenticated CoinGecko request, transaction submission, wallet or fulfilment is implemented. A future live integration would require independently authorized price acquisition, trusted finality and time, merchant authentication, protected state and reconciliation. The original receipt inspector's synthetic parsed objects are not proof of actual chain execution. No new permission, provider budget, or existing ledger has been modified.

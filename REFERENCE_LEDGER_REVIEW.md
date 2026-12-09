# Receipt Lens — Reference Ledger (synthetic-only laboratory)

The original receipt inspection checks a supplied parsed transfer. It is not a payment system and does not authenticate the provenance of the response. This separate laboratory adds reference binding and anti-replay state, without changing that inspector or the live entry point.

## Mechanism

A trusted operator registers immutable synthetic terms, including a unique 128-bit hexadecimal reference identifier, synthetic network, supported asset, exact raw amount, destination, issue time and expiry. USDC additionally requires an expected recipient token authority. The memo is MIDAS-RECEIPT-V1: followed by the SHA-256 digest of the canonical JSON terms. Exactly one current supported Memo instruction must match. A match from the existing transfer inspector, expected USDC authority and block timestamp within the reference window are required for a new binding.

The register uses a single trusted local SQLite file, created exclusively with permissions 0600. Unique constraints on the reference and the (network, signature) pair, a foreign key and BEGIN IMMEDIATE transactions serialize claims. Exact repeat evidence is idempotent, including retries after expiry. Conflicting evidence or an already-used reference/signature cannot create another association. Invalid observations do not consume references. A missing database is not silently reset on reopen.

## Reproduce

```sh
python3 -m unittest discover -v
python3 review_reference_ledger.py
python3 audit_reference_ledger.py
```

Optional: generate the static review page using `python3 review_reference_ledger.py --html docs/reference-ledger.html`.

The synthetic audit enumerates all length-four sequences over five events (two references and two candidate transaction signatures plus an invalid memo). An independent dictionary-based bijection oracle checks status, new-binding flag, mode, payment and fulfilment flags, row counts and stored associations after every operation. This gives 625 sequences, 2,500 transitions and 17,500 assertions. The 39 unit tests include exact retries, conflicting evidence, expiry, mismatch, token authority, rollback, persistence and concurrent claims. The 106 total tests include all 67 existing tests.

## Limitations and deployment boundary

Synthetic-mainnet and synthetic-devnet are laboratory namespaces, not claims about actual networks. Mode labels and supplied parsed objects cannot prove origin or finality. No new transaction, wallet, signature, RPC or provider request is made. The register intentionally does not handle live or imported evidence, certify payment, or authorize merchant fulfilment. Its uniqueness guarantee is scoped to a single intact SQLite database. It cannot prevent privileged database replacement or backup rollback, or coordinate independent stores. A production integration would require trusted finalized-chain acquisition, authenticated reference issuance, reconciliation, protected durable storage and appropriate security review. No automatic financial action is included.

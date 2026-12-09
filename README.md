# MIDAS | Receipt Lens
**Public release candidate v0.2 — 6 December 2026**

Receipt Lens is a consumer-facing, read-only inspector for supported public Solana transfers. Given a public transaction signature, an explicitly expected recipient account and amount, it compares the transfer instruction with successful finalized execution and net balance changes. It may attach a fresh indicative current EUR valuation from CoinGecko. It is designed to explain a receipt, **not** to certify invoice settlement or authorize merchant fulfillment.

A distinct Long Tail Consumer Apps project, independent of MIDAS Solana Observatory and Treasury Sentinel. AI-assisted implementation, built during the hackathon.



## EUR Reference Lock — synthetic denomination review (9 December 2026)

The new additive module fixes integer EUR cents, the exact asset, timestamped indicative EUR/token quote, token amount in atomic units, recipient and reference expiry. It uses exact rational arithmetic with ceiling rounding, not floating-point conversion. At a synthetic quote of EUR 0.94/USDC, EUR 50 corresponds to 53.191490 USDC. The rounding premium is bounded to one euro cent and less than one atomic unit's value. The validity window is at most 120 seconds after issue and at most 300 seconds after the quote.

```sh
python3 eur_reference.py --demo
python3 -m unittest discover -v
```

[Method and limitations](README_EUR_REFERENCE.md) · [reproduced synthetic report](EUR_REFERENCE_DEMO.json).

133 tests passed on 9 December (106 existing plus 27 new) from a clean public baseline checkout. All 4,096 deterministic arithmetic cases passed three independent cross-product/exact-premium checks each. Eight concurrent synthetic claims produce one binding and seven idempotent retries. The demo hash matched the earlier independent local run, and the original anti-replay audit was reproduced unchanged.

The EUR reference uses a **separate synthetic ledger**. It cannot synchronize uniqueness across the two laboratory registers or establish real payment finality. Imported-unverified quotes can be previewed, not registered; the original live inspector is unchanged. CoinGecko market data is not an executable conversion offer. No new API request, payment, real wallet, or fulfilment was performed.

## Reference Ledger — supplemental anti-replay review (9 December 2026)

**[Updated 64-second demonstration on X](https://x.com/michelerizzato_/status/2130581871213920725)** — edited captures of the actual public browser demonstrations and reproducible synthetic audit results. Earlier live evidence is identified separately; not a continuous screen recording or a new live test. The local Full HD source video was decoded in full before upload.

This additive offline laboratory binds immutable reference terms (asset, amount, destination, synthetic network, validity window and, for USDC, recipient token authority) to a SHA-256 reference carried in exactly one supported Memo instruction. The original receipt inspector and live path remain unchanged.

A private persistent SQLite register enforces at most one synthetic transaction per reference and one reference per network/signature. Exact retries are idempotent, changed evidence conflicts, and competing concurrent claims cannot create a duplicate association within the same ledger. A reproduced limitation of the original inspector is that repeated independent inspections of the same receipt both return MATCH; that is not payment certification.

- [Synthetic reference-ledger demonstration](https://michelerizzato81.github.io/midas-receipt-lens/docs/reference-ledger.html)
- [Method, integration scope and limitations](REFERENCE_LEDGER_REVIEW.md)
- [Independent bounded audit](REFERENCE_LEDGER_AUDIT.json) · [eight-case demonstration report](REFERENCE_LEDGER_DEMO.json)

```sh
python3 -m unittest discover -v
python3 review_reference_ledger.py
python3 audit_reference_ledger.py
```

Recorded on 9 December: 106 tests passed (67 original and 39 supplemental). A separate bounded oracle checked 625 four-event sequences, 2,500 transitions and 17,500 assertions, reopening the SQLite database before each transition. Reports were reproduced byte for byte. Concurrent tests use eight claimants and verify that at most one association is created. All new evidence is synthetic; competing same-signature payloads are deliberately artificial malformed or replayed evidence, not valid signed transactions. No live RPC, wallet, signing, payment, financial API, or fulfilment was performed. The laboratory rejects explicitly live/imported evidence and cannot establish blockchain provenance or finality. Earlier live transfer-inspection evidence remains separate.


## Public demonstration

- [Interactive synthetic demo](https://michelerizzato81.github.io/midas-receipt-lens/docs/)
- [56-second video on X](https://x.com/michelerizzato_/status/2129664710404706417)
- [Direct MP4](https://michelerizzato81.github.io/midas-receipt-lens/video/MIDAS_Receipt_Lens_Demo.mp4)

## Try the offline demo

Python 3.9+ standard library:

    python3 -m unittest -v
    python3 receipt.py --demo > demo.json
    python3 render_demo.py

Open docs/index.html directly in a browser. The five scenarios are generated by the actual inspection engine with synthetic transaction evidence and simulated prices. No external service or API key is needed.

## Start the local application

    python3 local_app.py

Open http://127.0.0.1:8765/ in your own browser. The server binds to loopback only; default mode permits synthetic examples, not external network calls. The user can select any of the five examples and export the structured JSON report. No receipt history is saved automatically.

For a real inspection, launch the local app explicitly with:

    python3 local_app.py --enable-live

Enter the public signature, exact expected recipient account, asset, amount and network, then consent to a one-time lookup. For USDC the destination is the exact SPL token account, not its wallet owner. A CoinGecko quote requires an independently authorized API key supplied securely to the process environment as RECEIPT_COINGECKO_API_KEY. The provided .env.example is empty and is not automatically loaded. A missing key means the EUR quote is unavailable; the application does not silently substitute a quote or poll a keyless endpoint. Do not paste credentials into the web form, source, chat or screenshots.

The application enforces one inspection at a time, at most six requests per minute, a small request body, an allow-listed local origin and host, a per-process request token, and fixed server-side provider destinations. No arbitrary URL, file path, secret key, signing, wallet connection, payment, custody, or on-chain action is accepted. There is no public-facing service or installed scheduler. These are local prototype safeguards, not an independently audited security claim. Do not expose the server to the Internet.

## CLI inspection

    python3 receipt.py --signature PUBLIC_SIGNATURE --destination PUBLIC_RECIPIENT --asset SOL --amount 0.5

The CLI supports a separately selected devnet network (testnet tokens have no monetary value). An explicit --public-diagnostic CLI option is designed for one public-keyless price request after observing a supported mainnet transfer, without automatic retries or recurring polling. Availability and permitted use depend on the provider. It does not substitute for an authenticated live integration check. Subsequent real Devnet and authenticated market tests are documented below.

## How CoinGecko API is used

SOL /simple/price or canonical USDC /simple/token_price/solana supplies EUR and the last-updated timestamp. Quotes are accepted only when present, positive, finite and sufficiently fresh. USDC is priced by its canonical Solana mint, never assumed equal to a euro or dollar. The value is **current indicative EUR**, not historical transaction value or executable conversion. CoinGecko is attributed in the report. Synthetic examples contain no market data. Keep real market data private unless redistribution is permitted by your applicable licence.

## How Solana is used

getTransaction with finalized commitment and jsonParsed encoding. Only one direct top-level native SOL System Program transfer, or a classic SPL transferChecked of canonical Solana USDC, is supported. A positive match requires successful execution, the matching transaction signature, appropriate account metadata, the exact destination and amount, and matching recipient and sender balance deltas. Unsupported or incomplete data fails closed. Missing transaction evidence is not proof of failure. No inferred inner transfers or complex swap settlement.

Sources:

- https://solana.com/developers/docs/rpc/http/gettransaction
- https://solana.com/developers/docs/rpc/json-structures
- https://docs.coingecko.com/reference/simple-price
- https://docs.coingecko.com/reference/simple-token-price
- https://developers.circle.com/stablecoins/usdc-contract-addresses

## Validation and release limitations

- 59 automated tests passed on EFESTO on 6 December 2026: native and SPL fixtures, malformed evidence, mismatches, missing quotes, local HTTP policy, consent, request limits and report identity validation.
- All five synthetic interactive scenarios were exercised in Chrome on macOS at exact viewports of 1100 × 1300 and 390 × 844. Live mode stayed disabled, and no horizontal overflow was measured. BROWSER_TEST_SUMMARY.json contains aggregate evidence. Optional browser_test.mjs reproduces the local browser test on macOS with Node.js 24 and Chrome installed; it launches and terminates an isolated test browser and a temporary loopback demo server.
- The December 6 release had only synthetic adapter tests. Subsequent separate live checks on 7 December are documented below; the subsequent bounded combined Mainnet test also passed (see below).
- No proof of invoice settlement, payer identity, ownership, spending authority or prevention of receipt reuse. A real merchant checkout additionally requires unique invoice reference validation, anti-replay controls, a trusted backend, and reconciliation. Do not release goods based on this prototype.
- No historical EUR valuation, complex swaps or inner transfers, Token-2022, wrapped SOL, noncanonical USDC, or automated payments.
- Submitted to the Long Tail Consumer Apps track on 6 December 2026. The original submission disclosed that live external API verification was outstanding; subsequent separate tests are described below. Receipt of the entry does not establish eligibility, selection or a prize.

## Demonstration video

A 56-second captioned MP4 is included at video/MIDAS_Receipt_Lens_Demo.mp4. It was generated from screenshots of the working application in Chrome, with all examples explicitly identified as synthetic. The video was decoded without errors and is now published on X; see the public demonstration links. See VIDEO_TEST_SUMMARY.json.

## Browser screenshots

The following four screenshots show synthetic results, not real receipts. An additional missing-evidence screenshot is included as a source for the demonstration video.

![Desktop](screenshots/desktop-verified.png)

![Mobile](screenshots/mobile-verified.png)

![USDC exact match](screenshots/scenario-1.png)

![Amount mismatch](screenshots/scenario-2.png)


## Post-submission live verification — 7 December 2026

The existing receipt engine validated a documented finalized Devnet direct native SOL transfer at slot 423108383, and rejected a wrong amount. No EUR value was assigned to testnet tokens. A separate authenticated private gateway check returned 2 valid fresh EUR quotes (SOL and canonical USDC). See AUTHENTICATED_GATEWAY_TEST_20261207.json. The first Mainnet block request was rejected by the RPC because the sample contained a newer transaction version. A subsequent combined Mainnet test passed, as documented below. The original form disclosed the earlier limitations; it has not been edited or duplicated. No invoice or actual payment was authorized or certified.


## Combined Mainnet integration — 7 December 2026

The unmodified receipt engine validated a supported direct native SOL transfer sampled from finalized slot 478621691, rejected mismatched amount and recipient, and calculated a current indicative EUR valuation using a fresh authenticated CoinGecko quote from the private shared gateway. The block sampler now permits RPC version 1 for sampling only, while the actual inspected transaction and receipt engine remain restricted to legacy/v0. The expected receipt details were derived from the sampled public instructions to check adapter compatibility; they were not an independent invoice. See MAINNET_COMBINED_TEST_20261207.json. No historical EUR value, merchant settlement or subscription-tier verification is claimed. No market data values, private addresses or credentials are published. The existing contest entry has not been edited or duplicated.


## Reviewer quick start — reproducible Mainnet sample

Additive post-submission reviewer aid, 7 December 2026. The existing receipt engine, public demo, video and contest form are unchanged.

Run the offline regression and explicitly labeled synthetic replay from a clean checkout:

```sh
python3 -m unittest -v
python3 review_mainnet.py --demo
```

All 67 offline tests passed (59 original and eight new). The new checks cover the sampled block and transaction request boundaries, two-request budget, rejection of v1 receipt transactions, mismatched destination/amount, and stale quotes.

For a real compatibility check, start the private bounded gateway with an independently authorized CoinGecko key stored in an operator-owned mode-0600 file outside the repository. If an approved local MIDAS gateway is already running, reuse its socket and cumulative ledger rather than starting duplicate gateways with a shared key.

Terminal 1:

```sh
python3 backend/run_gateway.py --authorized-key-file /path/to/private-key --state-dir /path/to/private-state --confirm-authorized
```

Terminal 2:

```sh
python3 review_mainnet.py --live --gateway-socket /path/to/private-state/gateway.sock
```

The default reviewed block is finalized Mainnet slot 478621691. The adapter requests that one block (at most 16 MB), samples one supported direct SOL transfer from its instructions, independently fetches that transaction at finalized commitment, validates it with the unmodified receipt engine and obtains at most one authenticated exact-asset quote. The sampler accepts an RPC block response with newer versions, but the inspected transaction must remain legacy or v0. The optional --slot argument selects a different finalized block; availability and supported transfers are not guaranteed. There is no automatic retry.

The command prints aggregate evidence without publishing wallet addresses, raw transaction identifiers, or market prices. The recorded live run passed both RPC calls (HTTP 200), the direct-transfer check, both negative controls and current indicative EUR valuation through the authenticated private gateway. See LIVE_REVIEW.json. The separate synthetic replay is in SYNTHETIC_REVIEW.json. Data by CoinGecko API.

**Scope:** the sample's expected amount and destination are derived from public instructions for this compatibility exercise, not supplied by an independent invoice. The output does not certify merchant settlement, ownership, a historical exchange rate, an executable valuation or a subscription tier. No transaction is created or signed. Judging remains pending.

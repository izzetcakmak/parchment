# Parchment

**An evidence-grounded web claim notary for GenLayer.**

Parchment lets anyone ask the network whether a public web page supports a short claim:
"this page says mainnet launches on 16 September", "this changelog says v2.1 removed
the admin key". The verdict is only stored when validators agree on it, and a
`SUPPORTED` or `CONTRADICTED` verdict must carry a verbatim quote that **every validator
finds again in its own, independently fetched copy of the page**. No evidence, no verdict.

Records stay alive: a claim can be re-checked later, every check is kept as a revision,
and the contract counts how often the verdict flipped. Other contracts can read the
current verdict through a one-line view call, so Parchment works as a building block for
bounties, insurance triggers, reputation, or governance conditions that depend on what a
public page says.

Built by [Pergamon Labs](https://izzetc.com) in Bergama, Türkiye. The name is a nod to
Pergamon, where parchment was perfected as a writing material.

## Live deployment

| Network | Contract | Links |
|---|---|---|
| GenLayer Studionet | `0xa8f083d2C77316608C3662443ba47Df51512f605` | [Explorer](https://explorer-studio.genlayer.com/address/0xa8f083d2C77316608C3662443ba47Df51512f605) · [Open in Studio](https://studio.genlayer.com/?import-contract=0xa8f083d2C77316608C3662443ba47Df51512f605) |

Studionet is GenLayer's hosted development network; its state can be reset over time.

---

## Why it exists

An LLM verdict on its own is easy to produce and hard to trust: two models can word their
answers differently, a model can invent a sentence that is not on the page, and a page can
contain text that tries to steer the model. Parchment answers each of these in code:

| Problem | What Parchment does |
|---|---|
| Two LLMs never answer identically | Validators compare only the **decision field** (`verdict`), not the wording |
| A model can invent evidence | The quote must be found verbatim in the page; the leader checks its own output and each validator checks it against **its own fetch** |
| One node can see a broken or stale page | Fetch errors are classified; a leader error is accepted only if the validator hits the **same** deterministic error |
| Page text can try to inject instructions | Prompt is built in the contract, inputs are bounded, and `<` `>` from the page are neutralised so page text cannot close the `<source>` delimiter |
| Web data changes over time | `recheck` appends a new revision instead of overwriting history, with a cooldown and a revision cap |

## How consensus works

`submit_claim` and `recheck` both run one non-deterministic block through
`gl.vm.run_nondet_unsafe(leader_fn, validator_fn)`.

**Leader**

1. Renders the page as text (`gl.nondet.web.render(url, mode="text")`) and normalises it
   (whitespace, typographic quotes and dashes, angle brackets).
2. Asks the LLM for `{"verdict", "quote", "reason"}` with `response_format="json"`.
3. Enforces grounding deterministically: if the verdict is `SUPPORTED` or `CONTRADICTED`
   but the quote is missing, too short (< 12 chars), too long (> 300) or not found in the
   page, the result is downgraded to `INCONCLUSIVE` with no quote.

**Validator**

1. If the leader errored: re-fetch the page and agree only if it fails with the same code
   (`SOURCE_UNREACHABLE` or `SOURCE_EMPTY`). Any other mismatch is a disagreement, which
   rotates the leader instead of locking in a bad state.
2. Reject malformed results (unknown verdict, quote on an `INCONCLUSIVE` result, length
   limits).
3. Fetch its own copy of the page and require the leader's quote to be present in it.
4. Run its own independent judgement on that copy and accept only if it reaches the same
   `verdict`. The quote and reason may differ; the decision may not.

This is Pattern 1 (partial field matching) from the GenLayer Equivalence Principle docs,
plus a deterministic evidence check that a plain LLM comparison cannot provide.

## State design

```
Parchment
├── owner: Address                  # set in the constructor, can be a cold/owner wallet
├── paused: bool
├── recheck_cooldown: u256          # seconds, default 3600, bounds 60 s to 30 days
├── claim_count: u256
├── claims: TreeMap[u256, Claim]    # current state of each record
├── history: TreeMap[u256, DynArray[Revision]]
├── claim_index: TreeMap[str, u256] # (url, normalised claim) -> id, prevents duplicates
└── by_author: TreeMap[Address, DynArray[u256]]

Claim    { author, url, claim, created_at, verdict, quote, reason, checked_at, checks, flips }
Revision { verdict, quote, reason, checked_at, requested_by }
```

Timestamps come from the transaction clock, which GenVM pins for every validator. Storage
is bounded per record: claims are at most 280 characters, quotes 300, reasons 280, and a
record keeps at most 32 revisions.

## API

| Method | Kind | Description |
|---|---|---|
| `__init__(owner: str)` | constructor | Owner address; empty string means the deployer |
| `submit_claim(url, claim) -> int` | write | Validate inputs, reach consensus, store record and first revision, return id |
| `recheck(claim_id) -> str` | write | Anyone, after the cooldown: re-verify, append a revision, count flips |
| `set_paused(bool)` | owner | Stop new submissions and rechecks |
| `set_recheck_cooldown(seconds)` | owner | 60 s to 30 days |
| `transfer_ownership(new_owner)` | owner | Hand the contract to another wallet |
| `get_claim(id) -> dict` | view | Current record, including `next_recheck_at` |
| `get_verdict(id) -> str` | view | `SUPPORTED`, `CONTRADICTED` or `INCONCLUSIVE` |
| `get_history(id) -> list` | view | Every revision with who requested it |
| `find_claim(url, claim) -> int` | view | Id of an existing record, or 0 |
| `get_claims(offset, limit) -> list` | view | Paginated list, at most 50 per page |
| `get_claims_by_author(address) -> list` | view | Ids submitted by an address |
| `get_config() -> dict` | view | Owner, paused flag, cooldown, count, revision cap |

Inputs are restricted on purpose: `https` only, public host names only (no `localhost`,
`.local`, `.internal`, IP literals, credentials or custom ports), URLs up to 512
characters, claims of 8 to 280 characters.

### Using Parchment from another contract

```python
# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
from genlayer import *

class Bounty(gl.Contract):
    notary: Address
    claim_id: u256
    paid: bool

    def __init__(self, notary: str, claim_id: int):
        self.notary = Address(notary)
        self.claim_id = u256(claim_id)
        self.paid = False

    @gl.public.write
    def settle(self) -> None:
        verdict = gl.get_contract_at(self.notary).view().get_verdict(int(self.claim_id))
        if verdict != "SUPPORTED":
            raise gl.vm.UserError("condition not met yet")
        self.paid = True
```

## Development

Requirements: Python 3.12+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

genvm-lint check contracts/parchment.py      # AST safety checks + SDK validation
genvm-lint typecheck contracts/parchment.py  # pyright against the GenLayer SDK
pytest -q                                    # 42 direct-mode tests, web and LLM mocked
```

The contract pins the GenVM runner `py-genlayer:1jb45...`, the runner used across the
GenLayer docs and project boilerplate. Direct-mode tests load that exact file with
genlayer-test 0.29.x against GenVM v0.2.16, the release that ships this runner (override
with `PARCHMENT_GENVM_VERSION`). On Windows, set `PYTHONUTF8=1` for the linter output.

The tests cover each verdict, hallucinated and too-short quotes, typographic
normalisation, delimiter injection, validator agreement and disagreement (different
verdict, evidence missing from the validator's copy, forged or malformed leader results,
matching and mismatching leader errors), unsafe URLs, claim limits, duplicates, cooldowns,
flips, the revision cap, owner controls, and pagination.

## Deploying

The constructor takes the owner wallet address, so the contract can be deployed from any
account and still be owned by your wallet.

**GenLayer Studio (no install).** Open [studio.genlayer.com](https://studio.genlayer.com),
create a contract, paste `contracts/parchment.py`, set the `owner` constructor field to your
wallet address and deploy. Studionet transactions are visible on
[explorer-studio.genlayer.com](https://explorer-studio.genlayer.com).

**GenLayer CLI.**

```bash
npm install -g genlayer
genlayer network set studionet
genlayer deploy --contract contracts/parchment.py --args 0xYOUR_OWNER_WALLET
```

Then try it:

1. `submit_claim("https://docs.genlayer.com/developers/networks", "Testnet Clarke runs GenVM v0.4")`
2. `get_claim(1)` shows the verdict, the quote and the reason.
3. After the cooldown, `recheck(1)` adds a revision.

## Limits and honest caveats

- Parchment notarises **what a page says**, not whether it is true. A quote proves the text
  exists in the page; whether that text entails the claim is the validators' LLM judgement.
- A page that changes between the leader's and the validators' fetch can block consensus
  (the transaction ends undetermined and nothing is stored). That is the intended failure
  mode: no record is better than a wrong one.
- Pages that need login, heavy client-side rendering or bot challenges may return little
  text and fail with `SOURCE_EMPTY`.
- Only the first 16,000 characters of a page are shown to the LLM; quotes are matched
  against the whole page.

## License

MIT © 2026 Pergamon Labs

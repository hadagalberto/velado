"""CNH check digits where the published implementations disagree.

There is no public official CNH check-digit specification (CONTRAN 886/2021
and 718/2017 only state "nine digits plus two check digits"). Two widely
used public implementations agree except when the first weighted remainder
is 10:

* felipecwb gist: DV2 = 0 if r2 == 10 else r2 - 2, which is negative, so
  no DV exists, when r2 is 0 or 1.
  https://gist.github.com/felipecwb/f32f70bf05bdf1ec5663
* validate-docbr: DV2 = r2 - 2, plus 11 if negative, then 0 if >= 10.
  https://github.com/alvarofpp/validate-docbr/blob/main/validate_docbr/CNH.py

Every nine-digit base must be issuable with some DV pair, so a rule that
leaves a base without any DV cannot be the issuer's rule for that base.
"""

import pytest

from velado import Entity, SessionVault, detect, pseudonymize

# Hand computation, weights 9..1 for r1 and 1..9 for r2 over the base digits:
# 000000093: r1 = 9*2 + 3*1 = 21 -> 21 mod 11 = 10, DV1 = 0.
#            r2 = 9*8 + 3*9 = 99 -> 0. gist: -2 (none); docbr: -2 + 11 = 9.
# 000000182: r1 = 1*3 + 8*2 + 2*1 = 21 -> 10, DV1 = 0.
#            r2 = 1*7 + 8*8 + 2*9 = 89 -> 1. gist: -1 (none); docbr: 10 -> 0.
# 000000085: r1 = 8*2 + 5*1 = 21 -> 10, DV1 = 0.
#            r2 = 8*8 + 5*9 = 109 -> 10. gist: 0; docbr: 10 - 2 = 8.
# 000000028: r1 = 2*2 + 8*1 = 12 -> 1, DV1 = 1. r2 = 2*8 + 8*9 = 88 -> 0. Both: 0.
VALID = ["00000009309", "00000018200", "00000008500", "00000008508", "00000002810"]
INVALID = ["00000009300", "00000018201", "00000008509", "00000002811"]


@pytest.mark.parametrize("value", VALID)
def test_cnh_accepts_each_published_variant(value: str) -> None:
    [finding] = detect(f"CNH: {value}", entities=[Entity.CNH])
    assert finding.confidence == 1.0


@pytest.mark.parametrize("value", INVALID)
def test_cnh_rejects_digits_outside_both_variants(value: str) -> None:
    [finding] = detect(f"CNH: {value}", entities=[Entity.CNH])
    assert finding.confidence == 0.3


def _variants(text: str) -> set[str]:
    digits = list(map(int, text[:9]))
    r1 = sum(d * w for d, w in zip(digits, range(9, 0, -1), strict=True)) % 11
    r2 = sum(d * w for d, w in zip(digits, range(1, 10), strict=True)) % 11
    discount = 2 if r1 == 10 else 0
    gist = 0 if r2 == 10 else r2 - discount
    docbr = (r2 - discount) % 11
    return {f"{r1 % 10}{d}" for d in (gist, 0 if docbr >= 10 else docbr) if d >= 0}


def test_cnh_surrogates_avoid_ambiguous_bases() -> None:
    # Surrogates must validate under both variants, so the two must agree.
    for seed in range(60):
        vault = SessionVault(key=seed.to_bytes(32))
        rendered = pseudonymize(
            "CNH: 00000009309", vault, entities=[Entity.CNH], default="surrogate"
        )
        value = rendered.removeprefix("CNH: ")
        assert value.isdecimal() and len(value) == 11
        assert _variants(value) == {value[9:]}

"""Generate synthetic values within the structural rules of each entity."""

from datetime import date
from functools import cache
from importlib.resources import files
from random import Random
from string import ascii_letters, ascii_uppercase
from string import digits as ascii_digits
from uuid import UUID

from ._checksums import (
    _cyclic_mod11_digit,
    _mod10_digit,
    boleto_from_barcode,
    cnh_digits,
    cns_suffix,
    cpf_digit,
    titulo_digits,
)
from ._formats import _IIN_BY_LENGTH, phone_value
from ._names import _STOP_TOKENS, PARTICLES, _gazetteer, _key
from ._normalization import normalize
from ._restore import digits
from ._types import Entity, Finding


@cache
def _gender_groups() -> tuple[frozenset[str], frozenset[str]]:
    resource = files("velado").joinpath("data", "ibge_given_name_gender.tsv")
    female: set[str] = set()
    male: set[str] = set()
    for row in resource.read_text("utf-8").splitlines()[1:]:
        group, name = row.split("\t")
        (female if group == "F" else male).add(name)
    return frozenset(female), frozenset(male)


@cache
def _name_pools() -> dict[str, tuple[str, ...]]:
    female, male = _gender_groups()
    names, _ = _gazetteer()
    return {
        label: tuple(sorted((names & group) - PARTICLES - _STOP_TOKENS))
        for label, group in (("F", female), ("M", male), ("", names))
    }


@cache
def _last_names() -> tuple[str, ...]:
    return tuple(sorted(_gazetteer()[1] - PARTICLES))


def _name(original: str, rng: Random) -> str | None:
    words = original.split()
    if not words:
        return None
    first, *others = words
    key = _key(first)
    female, male = _gender_groups()
    group = "F" if key in female else "M" if key in male else ""
    return " ".join(
        [rng.choice(_name_pools()[group]).title()]
        + [
            word.lower() if _key(word) in PARTICLES else rng.choice(_last_names()).title()
            for word in others
        ]
    )


def _random_text(rng: Random, alphabet: str, length: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(length))


def _number(rng: Random, length: int) -> str:
    return _random_text(rng, ascii_digits, length)


def _layout(original: str, replacement: str) -> str:
    # Preserve ASCII separators when the original has the same slot count.
    old = normalize(original).text
    slots = frozenset(ascii_letters + ascii_digits)
    if sum(char in slots for char in old) != len(replacement):
        return replacement
    values = iter(replacement)
    return "".join(next(values) if char in slots else char for char in old)


def _birth(original: str, value: str, rng: Random) -> str:
    born = date.fromordinal(
        rng.randrange(date(1900, 1, 1).toordinal(), date(2005, 1, 1).toordinal())
    )
    iso = born.isoformat()
    if digits(original) == value.replace("-", ""):
        return _layout(original, iso.replace("-", ""))
    separator = next((char for char in normalize(original).text if char in "/.-"), "/")
    return f"{born.day:02}{separator}{born.month:02}{separator}{born.year:04}"


def _barcode(value: str, rng: Random) -> str:
    collection = len(value) == 48
    if collection:
        barcode = value[:3] + _number(rng, 41)
    elif value.startswith("988"):
        barcode = value[:4] + "0" + "000000" + _number(rng, 33)
    else:
        barcode = value[:4] + _number(rng, 40)
    return boleto_from_barcode(barcode, collection=collection)


def _identifier(finding: Finding, rng: Random) -> str | None:
    entity, value = finding.entity, finding.normalized
    if entity is Entity.CNPJ:
        base = "".join(
            rng.choice(ascii_digits if char.isdecimal() else ascii_uppercase) for char in value[:12]
        )
        base += str(_cyclic_mod11_digit(base))
        base += str(_cyclic_mod11_digit(base))
        if len(set(base)) == 1:
            return None
        return f"{base[:2]}.{base[2:5]}.{base[5:8]}/{base[8:12]}-{base[12:]}"
    if entity is Entity.CNH:
        base = _number(rng, 9)
        check = cnh_digits(base)
        if check is None or len(set(base)) == 1:
            return None
        return base + "".join(map(str, check))
    if entity in {Entity.PIS, Entity.RENAVAM}:
        width = len(digits(finding.value))
        base = _number(rng, width - 1)
        return base + str(_cyclic_mod11_digit(base))
    if entity is Entity.TITULO_ELEITOR:
        width = len(digits(finding.value))
        base = _number(rng, width - 4).zfill(8) + value[8:10]
        return (base + titulo_digits(base))[-width:]
    if entity is Entity.CNS:
        width = 10 if value[0] in "12" else 13
        base = value[0] + _number(rng, width)
        suffix = cns_suffix(base)
        return base + suffix if len(suffix) + len(base) == 15 else None
    if entity is Entity.CREDIT_CARD:
        prefix = max(
            size
            for size, low, high in _IIN_BY_LENGTH[len(value)]
            if low <= int(value[:size]) <= high
        )
        base = value[:prefix] + _number(rng, len(value) - prefix - 1)
        return base + str(_mod10_digit(base))
    return _barcode(value, rng)


def surrogate(finding: Finding, rng: Random) -> str | None:
    entity, original, value = finding.entity, finding.value, finding.normalized
    if entity is Entity.CPF:
        base = _number(rng, 9)
        if len(set(base)) == 1:
            return None
        base += str(cpf_digit(base))
        base += str(cpf_digit(base))
        return f"{base[:3]}.{base[3:6]}.{base[6:9]}-{base[9:]}"
    if entity is Entity.PHONE:
        number = value[:6] + _number(rng, len(value) - 6)
        if phone_value(number[1:]) is None:
            return None
        return f"+55 ({number[3:5]}) {number[5:-4]}-{number[-4:]}"
    if entity is Entity.NAME:
        return _name(original, rng)
    if entity is Entity.ADDRESS:
        return f"Rua {rng.choice(_last_names()).title()}, {rng.randint(1, 99999)}"
    if entity is Entity.BIRTH_DATE:
        return _birth(original, value, rng)
    if entity is Entity.AGE:
        length = len(value)
        lo, hi = (0, 10) if length == 1 else (10, 100) if length == 2 else (100, 131)
        return str(rng.randrange(lo, hi)).zfill(len(digits(original)))
    if entity is Entity.EMAIL:
        return f"fake{rng.getrandbits(80):020x}@example.invalid"
    if entity is Entity.IPV4:
        return f"192.0.2.{rng.randrange(1, 255)}"
    if entity is Entity.IPV6:
        return f"2001:db8::{rng.getrandbits(32):x}"
    if entity is Entity.PIX_EVP:
        return str(UUID(int=rng.getrandbits(128), version=4))
    if entity is Entity.PLATE:
        result = _random_text(rng, ascii_uppercase, 3) + _number(rng, 1)
        middle = ascii_digits if value[4].isdigit() else ascii_uppercase
        return _layout(original, result + rng.choice(middle) + _number(rng, 2))
    if entity in {Entity.BANK_AGENCY, Entity.BANK_ACCOUNT, Entity.RG, Entity.CEP}:
        result = "".join(rng.choice(ascii_digits) if c.isdecimal() else c for c in value)
        return _layout(original, result) if result != "00000000" else None
    if entity is Entity.CNPJ:
        return _identifier(finding, rng)
    candidate = _identifier(finding, rng)
    return (
        _layout(original, candidate) if candidate is not None and len(set(candidate)) > 1 else None
    )

import re
from collections.abc import Iterator
from functools import cache
from importlib.resources import files
from unicodedata import normalize as unicode_normalize

from ._candidates import Candidate, Evidence
from ._types import Entity

PARTICLES = frozenset("d da das de do dos e".split())
LETTER = r"[^\W\d_]"
WORD = rf"{LETTER}(?:{LETTER}|[\u0300-\u036f]){{0,39}}"
# A hyphen after a letter continues a word. Otherwise it is a list marker.
_TOKEN = re.compile(
    rf"(?<![\w\u0300-\u036f])(?<![^\W\d_]-)(?<![\u0300-\u036f]-){WORD}(?:[-'\u2019]{WORD})?(?![\w\u0300-\u036f-])"
)
_TITLE = r"(?:sr[.ªa]?|sra\.?|dr\.?|dra\.?|senhor(?:a)?|doutor(?:a)?)"
PERSON_CUE = r"(?:paciente|cliente|titular|benefici[aá]ri[oa]|respons[aá]vel)"
_CUE = re.compile(
    rf"(?<!\w)(?:(?:nome(?: completo| d[oa] {PERSON_CUE})?|{PERSON_CUE})"
    rf"(?: ?[:=] ?| )(?:{_TITLE} )?|{_TITLE} |(?:meu nome [eé]|me chamo|chamo-me) )$",
    re.IGNORECASE,
)
# A field label or a title is strong enough evidence for a capitalised token
# outside the gazetteer, such as a rare or foreign name.
_STRONG_CUE = re.compile(
    rf"(?<!\w)(?:(?:nome(?: completo| d[oa] {PERSON_CUE})?|{PERSON_CUE}) ?[:=] ?(?:{_TITLE} )?"
    rf"|{_TITLE} )$",
    re.IGNORECASE,
)
_NONPERSON = re.compile(
    r"(?<!\w)(?:cidade|munic[ií]pio|empresa|marca|loja|estado|bairro|rua|avenida)"
    r"(?: ?[:=] ?| (?:de )?)$",
    re.IGNORECASE,
)
_COMPANY_SUFFIX = re.compile(r" (?:LTDA\b|S/?A\b|EIRELI\b|MEI\b)", re.IGNORECASE)
_STOP_TOKENS = frozenset(
    """
    atendimento atualizacao banco bairro brasil campos capital casa casas cidade cliente codigo
    conta contato dados departamento destino doutor doutora exemplo farmacia grupo hospital
    idade informe loja ltda marca mercado municipio nascimento natura nome novo nova paciente
    paulista pedido pessoas protocolo registro retorno rua sao santa santo setembro
    solicitacao solicitou suporte teste titular transporte viagem
    dr dra prof profa senhor senhora sr sra srta
    """.split()
)
# Field names that commonly follow a name on the same or the next line. The
# detector reads a line break as a space, so they must end a name explicitly.
_FIELD_WORDS = frozenset(
    """
    agencia bairro cartao celular cep cidade cnh cnpj cns contato cpf data email endereco
    estado fone idade nascimento nis nit obs observacao pis placa profissao renavam rg sexo
    tel telefone uf whatsapp
    """.split()
)
_FIELD_LABEL = re.compile(r" ?[:=]")
_AMBIGUOUS_FIRST = frozenset("amor aurora flor leao luz rosa vitoria".split())
_STOP_PHRASES = frozenset(
    {
        "belo horizonte",
        "campo grande",
        "caxias do sul",
        "duque de caxias",
        "feira de santana",
        "foz do iguacu",
        "joao pessoa",
        "juiz de fora",
        "mogi das cruzes",
        "porto alegre",
        "porto velho",
        "rio branco",
        "rio de janeiro",
        "santa maria",
        "santa rosa",
        "santo andre",
        "sao bernardo do campo",
        "sao jose",
        "sao jose dos campos",
        "sao luis",
        "sao paulo",
        "sao vicente",
        "vitoria da conquista",
        "casas bahia",
        "banco do brasil",
        "magazine luiza",
        "mercado livre",
        "ponto frio",
        "o boticario",
    }
)
_LONGEST_STOP = max(len(phrase.split()) for phrase in _STOP_PHRASES)


@cache
def _gazetteer() -> tuple[frozenset[str], frozenset[str]]:
    first: set[str] = set()
    last: set[str] = set()
    for row in files("velado").joinpath("data", "ibge_names.tsv").read_text("utf-8").splitlines():
        if not row.startswith("#"):
            kind, token = row.split("\t")
            (first if kind == "nome" else last).add(token)
    return frozenset(first), frozenset(last)


def _key(token: str) -> str:
    decomposed = unicode_normalize("NFKD", token.casefold())
    return "".join(c for c in decomposed if c.isascii() and c.isalpha())


def _parts(token: str) -> frozenset[str]:
    """Return the vocabulary keys of a token and of the parts of a hyphenated name."""
    return frozenset((_key(token), *map(_key, token.split("-"))))


def names(text: str) -> Iterator[Candidate]:
    first, last = _gazetteer()
    words = list(_TOKEN.finditer(text))
    keys = [_key(word[0]) for word in words]
    blocked_until = 0
    for index, word in enumerate(words):
        start, end = word.span()
        if start < blocked_until:
            continue
        # Read only a bounded sequence of adjacent words, even on inputs without punctuation.
        stop = index + 1
        while stop < min(index + 8, len(words)):
            previous_end = words[stop - 1].end()
            if words[stop].start() != previous_end + 1 or text[previous_end] != " ":
                break
            stop += 1
        for tail in range(min(index + _LONGEST_STOP, stop), index + 1, -1):
            if " ".join(keys[index:tail]) in _STOP_PHRASES:
                blocked_until = words[tail - 1].end()
                break
        key = keys[index]
        if _NONPERSON.search(text, max(0, start - 56), start):
            blocked_until = end
            for tail in range(index + 1, stop):
                if keys[tail] not in PARTICLES and not words[tail][0][0].isupper():
                    break
                blocked_until = words[tail].end()
            continue
        if start < blocked_until or key in _STOP_TOKENS:
            continue
        cue = _CUE.search(text, max(0, start - 72), start) is not None
        known_first = key in first or _key(word[0].partition("-")[0]) in first
        if not known_first:
            # Only an explicit person cue makes a surname-only token ("Leão") or,
            # after a field label or title, an unlisted capitalised token a name.
            if not (
                cue
                and word[0][0].isupper()
                and (_parts(word[0]) & last or _STRONG_CUE.search(text, max(0, start - 72), start))
            ):
                continue
        elif not cue and (not word[0][0].isupper() or word[0].isupper() or key in _AMBIGUOUS_FIRST):
            continue

        count = 1
        surname = False
        listed = known_first or bool(_parts(word[0]) & last)
        for tail in range(index + 1, stop):
            part = keys[tail]
            if part in PARTICLES:
                continue
            token = words[tail][0]
            is_last = bool(_parts(token) & last)
            is_first = bool(_parts(token) & first)
            if part in _STOP_TOKENS or part in _FIELD_WORDS:
                break
            # Once the name is established, an unlisted capitalised surname stays
            # in the span instead of reaching the model in clear. It must not be a
            # field label ("Endereço:") or an acronym after a mixed-case name.
            if (
                not is_last
                and not is_first
                and (
                    not token[0].isupper()
                    or _FIELD_LABEL.match(text, words[tail].end())
                    or (token.isupper() and not word[0].isupper())
                )
            ):
                break
            if not cue and (not token[0].isupper() or token.isupper()):
                break
            surname |= is_last
            listed |= is_last or is_first
            count += 1
            end = words[tail].end()

        # Unlisted tokens alone ("Nome: Plano Ouro") are not enough evidence.
        if not listed or (not cue and not surname):
            continue
        if _COMPANY_SUFFIX.match(text, end) or (end < len(text) and text[end] == "@"):
            blocked_until = end
            continue
        if start and text[start - 1] == "@":
            continue
        confidence = (0.95 if count > 1 else 0.85) if cue else 0.75
        if not known_first:
            confidence = 0.8
        value = unicode_normalize("NFC", text[start:end])
        yield Candidate(start, end, Entity.NAME, value, Evidence.NAME_OR_NER, confidence=confidence)
        blocked_until = end

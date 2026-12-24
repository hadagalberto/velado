import re
from collections.abc import Iterator
from datetime import date
from unicodedata import normalize as unicode_normalize

from ._candidates import Candidate, Evidence
from ._formats import DROP_SEPARATORS
from ._names import PERSON_CUE, WORD, names
from ._types import Entity

_FLAGS = re.IGNORECASE
_LABEL_GAP = r"(?: ?[:=#] ?| )"
_NUMBER_MARK = r"(?:(?:n[.º°o]{1,3}|n[uú]mero) ?)?"
_UF = r"(?:AC|AL|AM|AP|BA|CE|DF|ES|GO|MA|MG|MS|MT|PA|PB|PE|PI|PR|RJ|RN|RO|RR|RS|SC|SE|SP|TO)"
_NUMERIC_END = r"(?!\w| ?[./-] ?[0-9]| ?- ?[a-z]|[./][a-z]| [0-9])"
_DATE = re.compile(
    rf"(?<!\w)(?:data (?:de )?(?:nascimento|nasc\.?)|nascimento|nasc\.?(?: em)?|"
    r"nascid[oa] em|nasceu em|d[.]?n[.]?)"
    rf"{_LABEL_GAP}(?P<value>(?:[0-9]{{4}} ?- ?[0-9]{{2}} ?- ?[0-9]{{2}}|"
    r"[0-9]{1,2} ?(?P<sep>[/.-]) ?[0-9]{1,2} ?(?P=sep) ?[0-9]{4}))"
    r"(?!\w| ?[/.-] ?[0-9])",
    _FLAGS,
)
_AGE = re.compile(
    r"(?<![\w+-])(?<![0-9][,.])(?P<value>[0-9]{1,3})(?!\w|[,.][0-9]|[-/]\w)",
)
_AGE_LABEL = re.compile(rf"(?<!\w)idade(?: de |{_LABEL_GAP})$", _FLAGS)
_YEAR_OLD = re.compile(r" anos?\b", _FLAGS)
_AGE_SUFFIX = re.compile(r" anos? de idade\b", _FLAGS)
_AGE_OTHER_UNIT = re.compile(r" (?:meses?|dias?|semanas?|horas?|minutos?)\b", _FLAGS)
_PERSON_AGE = re.compile(
    rf"(?<!\w){PERSON_CUE}(?: ?[:=] ?| )(?:{WORD}(?: {WORD}){{0,6}})?(?:, ?| com )$",
    _FLAGS,
)

# Legacy RG shapes vary by state. The national CIN uses CPF (Decree 10.977/2022, art. 3).
# https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2022/decreto/d10977.htm
_RG = re.compile(
    rf"(?<!\w)(?:r[.]?g\.?|registro geral|carteira de identidade){_LABEL_GAP}{_NUMBER_MARK}"
    rf"(?P<value>(?P<uf>{_UF} ?[-.]? ?)?[0-9](?:[. -]{{0,3}}[0-9]){{4,9}}(?: ?-? ?X)?)"
    rf"{_NUMERIC_END}",
    _FLAGS,
)
# BCB SVR layout describes agency, account and optional account check character.
# https://www.bcb.gov.br/content/estabilidadefinanceira/Documents/Leiaute_de_documentos/Informa%C3%A7%C3%B5es%20arquivos%20SVR.pdf#page=10
_DV = r"(?: ?- ?[0-9X])?"
_AGENCY_LABEL = r"(?:ag[eê]ncia(?: banc[aá]ria)?|ag\.?)"
_AGENCY = re.compile(
    rf"(?<!\w){_AGENCY_LABEL}{_LABEL_GAP}{_NUMBER_MARK}"
    rf"(?P<value>[0-9](?: ?[0-9]){{0,4}}{_DV}){_NUMERIC_END}",
    _FLAGS,
)
_ACCOUNT = re.compile(
    rf"(?<!\w)(?:(?:conta[ -](?:corrente|poupan[cç]a|banc[aá]ria|sal[aá]rio|de pagamento)|"
    rf"c\s?/\s?c|c\.c\.|cc){_LABEL_GAP}|conta ?[:=#] ?|(?P<bare>conta )){_NUMBER_MARK}"
    rf"(?P<value>[0-9](?:[. ]{{0,2}}[0-9]){{3,19}}(?P<dv> ?- ?[0-9X])?){_NUMERIC_END}"
    r"(?! (?:reais?|centavos?)\b)",
    _FLAGS,
)
_BANK_CONTEXT = re.compile(
    rf"(?<!\w)(?:{_AGENCY_LABEL}{_LABEL_GAP}{_NUMBER_MARK}[0-9][0-9.Xx -]{{0,13}}"
    r"|dados banc[aá]rios ?[:=] ?|banco ?[:=] ?[\w ]{1,30})(?:[,;/] ?| e | )$",
    _FLAGS,
)

# The field order and s/n marker follow the Correios addressing guide.
# https://www.correios.com.br/enviar/precisa-de-ajuda/guia-de-enderecamento/guia-de-enderecamento
_STREET_TYPE = (
    r"(?:rua|r\.|avenida|av\.?|travessa|tv\.?|rodovia|rod\.?|alameda|al\.|estrada|"
    r"pra[cç]a|p[cç]a\.?|largo|ladeira|viela|via|quadra|servid[aã]o)"
)
_ADDRESS_LABEL = re.compile(rf"(?<!\w)(?:endere[cç]o|logradouro){_LABEL_GAP}$", _FLAGS)
# "via" and "TV" are also a preposition and an appliance ("via Pix 500", "TV LG 50").
_WEAK_STREET = re.compile(r"(?:via|TV) ")
_FIELD_SEPARATOR = r"(?: ?[,/-] ?| )"
_ADDRESS_WORD = (
    r"(?!(?:n[.º°]|bairro\b|cep\b|cidade\b|munic[ií]pio\b|uf\b|km\b|s/n\b|"
    r"cpf\b|cnpj\b|rg\b|idade\b|conta\b|paciente\b|telefone\b|cliente\b|"
    r"ligue\b|retorno\b|reuni[aã]o\b|em\b|foi\b|est[aá]\b|h[aá]\b))"
    rf"{WORD}(?:[-'\u2019]{WORD})?(?![\w'\u2019-])"
)
_ADDRESS_WORDS = rf"{_ADDRESS_WORD}(?: {_ADDRESS_WORD}){{0,6}}"
_STREET = re.compile(
    rf"(?<!\w){_STREET_TYPE} (?:{_UF}-[0-9]{{3}}(?!\w)|BR-[0-9]{{3}}(?!\w)|"
    rf"[0-9]{{1,4}}(?: {_ADDRESS_WORDS})?(?!\w)|"
    rf"(?:(?:dr|dra|prof|profa|cel|pres|dep|gov|pe|mal|gen)\. )?{_ADDRESS_WORDS})",
    _FLAGS,
)
_HOUSE = re.compile(
    rf"{_FIELD_SEPARATOR}{_NUMBER_MARK}(?:s ?/ ?n|km ?[0-9]{{1,4}}(?:[,.][0-9]{{1,3}})?"
    r"|[0-9]{1,6}[a-z]?)(?!\w|[./-][0-9])",
    _FLAGS,
)
_UNIT = (
    r"(?:apartamento|ap\.?|apto\.?|bloco|bl\.?|casa|sala|loja|conjunto|lote|andar) [0-9a-z]{1,6}"
    r"|fundos"
)
_COMPLEMENT = re.compile(
    rf"{_FIELD_SEPARATOR}(?:{_UNIT}|complemento ?[:=] ?(?:{_UNIT}|[0-9]{{1,6}}|{_ADDRESS_WORDS}))"
    r"(?!\w|[.@][\w@])",
    _FLAGS,
)
_NEIGHBORHOOD = re.compile(rf"{_FIELD_SEPARATOR}bairro(?: ?[:=] ?| ){_ADDRESS_WORDS}", _FLAGS)
_CITY = re.compile(
    rf"{_FIELD_SEPARATOR}(?:(?:cidade|munic[ií]pio)(?: ?[:=] ?| ))?{_ADDRESS_WORDS}"
    rf"(?:(?: ?[/,-] ?| )(?:UF ?[:=] ?)?\b{_UF}\b| ?\({_UF}\))",
    _FLAGS,
)
_UNLABELLED_NEIGHBORHOOD = re.compile(rf" ?[,-] ?{_ADDRESS_WORDS}(?= ?[,-])", _FLAGS)
_ZIP = re.compile(
    rf"{_FIELD_SEPARATOR}(?:CEP{_LABEL_GAP})?(?!0(?: ?0){{4}} ?-? ?0(?: ?0){{2}}\b)"
    r"[0-9](?: ?[0-9]){4} ?-? ?[0-9](?: ?[0-9]){2}(?!\w|[./-][0-9]| [0-9])",
    _FLAGS,
)


def _birth_dates(text: str) -> Iterator[Candidate]:
    for match in _DATE.finditer(text):
        start, end = match.span("value")
        display = text[start:end].replace(" ", "")
        parts = [int(part) for part in re.split(r"[/.-]", display)]
        year, month, day = parts if match["sep"] is None else parts[::-1]
        try:
            value = date(year, month, day).isoformat()
        except ValueError:
            continue
        yield Candidate(
            start, end, Entity.BIRTH_DATE, value, Evidence.CONTEXTUAL_NUMBER, confidence=0.97
        )


def _ages(text: str) -> Iterator[Candidate]:
    for match in _AGE.finditer(text):
        start, end = match.span("value")
        value = int(match["value"])
        if value > 130:
            continue
        if _AGE_LABEL.search(text, max(0, start - 16), start):
            if _AGE_OTHER_UNIT.match(text, end):
                continue
            confidence = 0.95
        elif _AGE_SUFFIX.match(text, end) or (
            _YEAR_OLD.match(text, end) and _PERSON_AGE.search(text, max(0, start - 100), start)
        ):
            confidence = 0.85
        else:
            continue
        yield Candidate(
            start, end, Entity.AGE, str(value), Evidence.CONTEXTUAL_NUMBER, confidence=confidence
        )


def _identifiers(text: str, entities: frozenset[Entity]) -> Iterator[Candidate]:
    for entity, pattern in (
        (Entity.RG, _RG),
        (Entity.BANK_AGENCY, _AGENCY),
        (Entity.BANK_ACCOUNT, _ACCOUNT),
    ):
        if entity not in entities:
            continue
        for match in pattern.finditer(text):
            confidence = 0.9
            if entity is Entity.BANK_ACCOUNT and match["bare"] is not None:
                if not _BANK_CONTEXT.search(text, max(0, match.start() - 60), match.start()):
                    if match["dv"] is None:
                        continue
                    confidence = 0.85
            start, end = match.span("value")
            value = match["value"].translate(DROP_SEPARATORS).upper()
            if entity is Entity.RG:
                digits_start = 2 if match["uf"] else 0
                if len(value[digits_start:]) > 10:
                    continue
            yield Candidate(
                start, end, entity, value, Evidence.CONTEXTUAL_NUMBER, confidence=confidence
            )


def _addresses(text: str) -> Iterator[Candidate]:
    for street in _STREET.finditer(text):
        start, end = street.span()
        cep = _ZIP.match(text, end)
        house = None if cep else _HOUSE.match(text, end)
        if house:
            end = house.end()
        for _ in range(3):
            complement = _COMPLEMENT.match(text, end)
            if not complement:
                break
            end = complement.end()
        neighborhood = _NEIGHBORHOOD.match(text, end)
        if neighborhood:
            end = neighborhood.end()

        # Accept locality before or after CEP. An unlabelled neighborhood needs
        # a following municipality and UF to distinguish it from prose.
        cep = cep or _ZIP.match(text, end)
        if cep:
            end = cep.end()
        city = _CITY.match(text, end)
        if not city and not neighborhood:
            unlabelled = _UNLABELLED_NEIGHBORHOOD.match(text, end)
            if unlabelled:
                city = _CITY.match(text, unlabelled.end())
        if city:
            end = city.end()
            if not cep and (cep := _ZIP.match(text, end)):
                end = cep.end()
        labelled = _ADDRESS_LABEL.search(text, max(0, start - 24), start) is not None
        if city or cep or neighborhood:
            confidence = 0.95
        elif house and (labelled or not _WEAK_STREET.match(text, start)):
            confidence = 0.85
        elif labelled:
            confidence = 0.7
        else:
            continue
        yield Candidate(
            start,
            end,
            Entity.ADDRESS,
            unicode_normalize("NFC", text[start:end]),
            Evidence.ADDRESS,
            confidence=confidence,
        )


def contextual(text: str, entities: frozenset[Entity]) -> Iterator[Candidate]:
    if Entity.NAME in entities:
        yield from names(text)
    if Entity.ADDRESS in entities:
        yield from _addresses(text)
    if Entity.AGE in entities:
        yield from _ages(text)
    if Entity.BIRTH_DATE in entities:
        yield from _birth_dates(text)
    yield from _identifiers(text, entities)

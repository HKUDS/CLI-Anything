from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as StdET
from typing import Any

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from cli_anything.medical_literature.models import Study, classify_evidence

USER_AGENT = "CLI-Anything-Medical-Literature/0.1 (local research CLI)"
TIMEOUT_SECONDS = 25


class SourceError(RuntimeError):
    """A literature source could not be queried or parsed."""


def _request(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SourceError(f"request failed: {exc}") from exc


def _json(url: str) -> dict[str, Any]:
    try:
        return json.loads(_request(url))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceError(f"invalid JSON response: {exc}") from exc


def _query_url(base: str, params: dict[str, str | int]) -> str:
    return f"{base}?{urllib.parse.urlencode(params)}"


def _text(node: Any, path: str) -> str:
    found = node.find(path)
    if found is None:
        return ""
    return " ".join("".join(found.itertext()).split())


def _year(value: str) -> str:
    match = re.search(r"\b(?:19|20)\d{2}\b", value or "")
    return match.group(0) if match else ""


def parse_pubmed_xml(data: bytes) -> list[Study]:
    try:
        root = ElementTree.fromstring(data)
    except (StdET.ParseError, ValueError, DefusedXmlException) as exc:
        raise SourceError(f"invalid PubMed XML response: {exc}") from exc

    studies: list[Study] = []
    for article in root.findall(".//PubmedArticle"):
        citation = article.find("./MedlineCitation")
        if citation is None:
            continue
        pmid = _text(citation, "./PMID")
        article_node = citation.find("./Article")
        if not pmid or article_node is None:
            continue
        title = _text(article_node, "./ArticleTitle")
        authors = []
        for author in article_node.findall("./AuthorList/Author"):
            name = " ".join(
                part for part in (_text(author, "./ForeName"), _text(author, "./LastName")) if part
            )
            if name:
                authors.append(name)
        journal = _text(article_node, "./Journal/Title")
        date_text = " ".join(
            part for part in (
                _text(article_node, "./Journal/JournalIssue/PubDate/Year"),
                _text(article_node, "./Journal/JournalIssue/PubDate/MedlineDate"),
            ) if part
        )
        publication_types = [
            " ".join(item.itertext()).strip()
            for item in article_node.findall("./PublicationTypeList/PublicationType")
        ]
        abstract = " ".join(
            " ".join(" ".join(item.itertext()).split())
            for item in article_node.findall("./Abstract/AbstractText")
        )
        doi = ""
        for identifier in article.findall(".//ELocationID"):
            if identifier.attrib.get("EIdType", "").casefold() == "doi":
                doi = "".join(identifier.itertext()).strip()
                break
        studies.append(Study(
            title=title or "Untitled PubMed record",
            source="PubMed",
            evidence_level=classify_evidence(title, publication_types),
            authors=", ".join(authors),
            journal=journal,
            year=_year(date_text),
            pmid=pmid,
            doi=doi,
            abstract=abstract,
            url=f"https://pubmed.ncbi.nlm.nih.gov/{urllib.parse.quote(pmid)}/",
        ))
    return studies


def search_pubmed(query: str, limit: int) -> list[Study]:
    search_url = _query_url("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", {
        "db": "pubmed", "term": query, "retmax": limit, "retmode": "json", "sort": "relevance",
    })
    payload = _json(search_url)
    ids = payload.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    fetch_url = _query_url("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", {
        "db": "pubmed", "id": ",".join(ids), "rettype": "abstract", "retmode": "xml",
    })
    return parse_pubmed_xml(_request(fetch_url))


def _europepmc_record(item: dict[str, Any]) -> Study:
    title = item.get("title") or "Untitled Europe PMC record"
    pmid = str(item.get("pmid") or "")
    doi = item.get("doi") or ""
    types = item.get("pubTypeList", {}).get("pubType", [])
    if isinstance(types, str):
        types = [types]
    authors = item.get("authorString") or ""
    return Study(
        title=title,
        source="Europe PMC",
        evidence_level=classify_evidence(title, types),
        authors=authors,
        journal=item.get("journalTitle") or "",
        year=str(item.get("firstPublicationDate") or item.get("pubYear") or "")[:4],
        pmid=pmid,
        doi=doi,
        abstract=" ".join((item.get("abstractText") or "").split()),
        url=(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else f"https://doi.org/{doi}" if doi else ""),
    )


def search_europe_pmc(query: str, limit: int) -> list[Study]:
    url = _query_url("https://www.ebi.ac.uk/europepmc/webservices/rest/search", {
        "query": query, "format": "json", "resultType": "core", "pageSize": limit,
    })
    payload = _json(url)
    return [
        record for item in payload.get("resultList", {}).get("result", [])
        if (record := _europepmc_record(item)) and (record.pmid or record.doi)
    ]


def _clinical_trial(study: dict[str, Any]) -> Study | None:
    protocol = study.get("protocolSection") or {}
    identification = protocol.get("identificationModule") or {}
    status = protocol.get("statusModule") or {}
    description = protocol.get("descriptionModule") or {}
    nct_id = identification.get("nctId") or ""
    title = identification.get("briefTitle") or identification.get("officialTitle") or ""
    if not nct_id or not title:
        return None
    return Study(
        title=title,
        source="ClinicalTrials.gov",
        evidence_level="Clinical trial registry",
        year=str((status.get("studyFirstSubmitDate") or "")[:4]),
        nct_id=nct_id,
        doi="",
        abstract=" ".join((description.get("briefSummary") or "").split()),
        url=f"https://clinicaltrials.gov/study/{urllib.parse.quote(nct_id)}",
        status=status.get("overallStatus") or "",
    )


def search_clinical_trials(query: str, limit: int) -> list[Study]:
    url = _query_url("https://clinicaltrials.gov/api/v2/studies", {
        "query.term": query, "pageSize": limit, "format": "json",
    })
    payload = _json(url)
    return [
        parsed for item in payload.get("studies", [])
        if (parsed := _clinical_trial(item)) is not None
    ]


def _openalex_record(item: dict[str, Any]) -> Study | None:
    title = item.get("title") or ""
    ids = item.get("ids") or {}
    doi = (ids.get("doi") or "").removeprefix("https://doi.org/")
    pmid = (ids.get("pmid") or "").rsplit("/", 1)[-1]
    if not title or not (doi or pmid):
        return None
    return Study(
        title=title,
        source="OpenAlex",
        evidence_level=classify_evidence(title, item.get("type_crossref") or item.get("type") or ""),
        year=str(item.get("publication_year") or ""),
        pmid=pmid,
        doi=doi,
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else f"https://doi.org/{doi}",
        retracted=item.get("is_retracted"),
        citation_count=item.get("cited_by_count"),
    )


def search_openalex(query: str, limit: int) -> list[Study]:
    url = _query_url("https://api.openalex.org/works", {
        "search": query, "per-page": limit,
        "select": "id,doi,ids,title,publication_year,type,type_crossref,is_retracted,cited_by_count",
    })
    payload = _json(url)
    return [
        parsed for item in payload.get("results", [])
        if (parsed := _openalex_record(item)) is not None
    ]


SOURCES = (
    ("PubMed", search_pubmed),
    ("Europe PMC", search_europe_pmc),
    ("ClinicalTrials.gov", search_clinical_trials),
    ("OpenAlex", search_openalex),
)


def search_all(query: str, limit: int) -> tuple[list[Study], list[dict[str, str]], list[str]]:
    studies: list[Study] = []
    consulted: list[dict[str, str]] = []
    errors: list[str] = []
    for name, search in SOURCES:
        try:
            found = search(query, limit)
            studies.extend(found)
            consulted.append({"source": name, "status": "ok", "results": str(len(found))})
        except SourceError as exc:
            errors.append(f"{name}: {exc}")
            consulted.append({"source": name, "status": "error", "results": "0"})
    return studies, consulted, errors

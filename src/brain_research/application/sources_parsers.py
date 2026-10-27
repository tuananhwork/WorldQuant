"""Sources parsers: parse_arxiv_atom, parse_rss_feed, parse_sec_atom, parse_fred_csv and related definitions."""

from __future__ import annotations

import json
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any

logger = logging.getLogger(__name__)


def parse_arxiv_atom(xml_text: str) -> list[dict[str, Any]]:
    """Parse arXiv Atom XML response into structured academic paper records."""
    papers: list[dict[str, Any]] = []
    if not xml_text or "<feed" not in xml_text:
        return papers

    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns):
            title_node = entry.find("atom:title", ns)
            summary_node = entry.find("atom:summary", ns)
            published_node = entry.find("atom:published", ns)
            id_node = entry.find("atom:id", ns)

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            summary = (
                " ".join(summary_node.text.split())
                if summary_node is not None and summary_node.text
                else ""
            )
            published = (
                published_node.text.strip()
                if published_node is not None and published_node.text
                else ""
            )
            link = id_node.text.strip() if id_node is not None and id_node.text else ""
            categories = [
                c.attrib.get("term", "")
                for c in entry.findall("atom:category", ns)
                if c.attrib.get("term")
            ]

            if title:
                papers.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": published,
                        "link": link,
                        "categories": categories,
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse arXiv Atom XML: %s", exc)

    return papers


def parse_rss_feed(xml_text: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 feed response into structured paper/article records."""
    papers: list[dict[str, Any]] = []
    if not xml_text or ("<rss" not in xml_text and "<channel" not in xml_text):
        return papers

    try:
        root = ET.fromstring(xml_text)
        items = root.findall(".//item")
        for item in items:
            title_node = item.find("title")
            link_node = item.find("link")
            desc_node = item.find("{http://purl.org/rss/1.0/modules/content/}encoded")
            if desc_node is None:
                desc_node = item.find("description")
            pub_node = item.find("pubDate")

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            link = (
                link_node.text.strip()
                if link_node is not None and link_node.text
                else ""
            )
            raw_desc = (
                desc_node.text.strip()
                if desc_node is not None and desc_node.text
                else ""
            )
            summary = re.sub("<[^<]+?>", "", raw_desc).strip()
            published = (
                pub_node.text.strip() if pub_node is not None and pub_node.text else ""
            )

            if title:
                papers.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": published,
                        "link": link,
                        "categories": ["research-publication"],
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse RSS 2.0 XML: %s", exc)

    return papers


def parse_sec_atom(xml_text: str) -> list[dict[str, Any]]:
    """Parse SEC EDGAR Atom response into structured filing records."""
    filings: list[dict[str, Any]] = []
    if not xml_text or "<feed" not in xml_text:
        return filings

    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns):
            title_node = entry.find("atom:title", ns)
            summary_node = entry.find("atom:summary", ns)
            updated_node = entry.find("atom:updated", ns)
            link_node = entry.find("atom:link", ns)

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            summary = (
                " ".join(summary_node.text.split())
                if summary_node is not None and summary_node.text
                else ""
            )
            updated = (
                updated_node.text.strip()
                if updated_node is not None and updated_node.text
                else ""
            )
            link = link_node.attrib.get("href", "") if link_node is not None else ""

            if title:
                filings.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": updated,
                        "link": link,
                        "categories": ["sec-corporate-filing"],
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse SEC EDGAR Atom XML: %s", exc)

    return filings


def parse_fred_csv(csv_text: str, series_id: str = "") -> dict[str, Any]:
    """Parse FRED CSV series into latest macro observation and regime insight."""
    lines = [line.strip() for line in csv_text.splitlines() if line.strip()]
    if not lines or len(lines) < 2:
        return {
            "series_id": series_id,
            "latest_date": "",
            "latest_value": None,
            "regime": "No data",
        }

    header = lines[0].split(",")
    inferred_sid = series_id or (header[1] if len(header) > 1 else "MACRO")

    latest_date = ""
    latest_val: float | None = None
    for line in reversed(lines[1:]):
        parts = line.split(",")
        if len(parts) >= 2:
            date_str, val_str = parts[0].strip(), parts[1].strip()
            if val_str and val_str != ".":
                try:
                    latest_val = float(val_str)
                    latest_date = date_str
                    break
                except ValueError:
                    continue

    regime = "Neutral"
    if latest_val is not None:
        if inferred_sid == "T10Y2Y":
            regime = (
                "Normal slope / Low recession risk"
                if latest_val >= 0
                else "Inverted yield curve / High recession risk"
            )
        elif inferred_sid == "VIXCLS":
            regime = (
                "High market volatility / Stress"
                if latest_val > 25
                else "Low-to-moderate market volatility"
            )
        else:
            regime = f"Latest observation: {latest_val}"

    return {
        "series_id": inferred_sid,
        "latest_date": latest_date,
        "latest_value": latest_val,
        "regime": regime,
    }


def parse_sec_facts(json_text: str) -> dict[str, Any]:
    """Parse SEC EDGAR company facts or concept JSON into fundamental accounting metrics."""
    try:
        data = json.loads(json_text)
        entity_name = data.get("entityName", "Unknown Entity")
        tag = data.get("tag", "Financial Metric")

        if "units" in data and isinstance(data["units"], dict):
            usd_list = data["units"].get("USD", [])
            recent_val = None
            recent_fy = None
            recent_filed = None
            for u in reversed(usd_list):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    recent_val = u["val"]
                    recent_fy = u.get("fy")
                    recent_filed = u.get("filed") or (
                        u.get("acceptanceDateTime", "")[:10]
                        if u.get("acceptanceDateTime")
                        else None
                    )
                    break
            return {
                "entity_name": entity_name,
                "tag": tag,
                "val": recent_val,
                "fy": recent_fy,
                "filed": recent_filed,
                "revenues": recent_val,
                "net_income": None,
            }

        us_gaap = data.get("facts", {}).get("us-gaap", {})
        rev_val = None
        recent_filed = None
        rev_key = (
            "Revenues"
            if "Revenues" in us_gaap
            else "RevenueFromContractWithCustomerExcludingAssessedTax"
        )
        if rev_key in us_gaap:
            for u in reversed(us_gaap[rev_key].get("units", {}).get("USD", [])):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    rev_val = u["val"]
                    recent_filed = u.get("filed") or (
                        u.get("acceptanceDateTime", "")[:10]
                        if u.get("acceptanceDateTime")
                        else None
                    )
                    break

        net_val = None
        if "NetIncomeLoss" in us_gaap:
            for u in reversed(us_gaap["NetIncomeLoss"].get("units", {}).get("USD", [])):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    net_val = u["val"]
                    if not recent_filed:
                        recent_filed = u.get("filed") or (
                            u.get("acceptanceDateTime", "")[:10]
                            if u.get("acceptanceDateTime")
                            else None
                        )
                    break

        return {
            "entity_name": entity_name,
            "tag": "Revenues/NetIncome",
            "val": rev_val or net_val,
            "revenues": rev_val,
            "net_income": net_val,
            "filed": recent_filed,
        }
    except Exception as exc:
        logger.warning("Failed to parse SEC facts JSON: %s", exc)
        return {
            "entity_name": "Unknown",
            "tag": "Unknown",
            "val": None,
            "revenues": None,
            "net_income": None,
            "filed": None,
        }

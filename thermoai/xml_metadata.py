"""Parse raster and registration metadata with DTDs and entities forbidden."""
from xml.etree import ElementTree

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring


def parse_metadata_xml(text: str) -> ElementTree.Element:
    """Execute parse metadata xml."""
    try:
        return fromstring(text, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise ElementTree.ParseError("Unsupported XML metadata declaration") from exc

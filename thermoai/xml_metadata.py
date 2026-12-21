"""Read raster and registration metadata without allowing DTDs or custom entities."""
from xml.etree import ElementTree


class _MetadataBuilder(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ElementTree.ParseError("Document type declarations are not supported in metadata")


def parse_metadata_xml(text: str) -> ElementTree.Element:
    parser = ElementTree.XMLParser(target=_MetadataBuilder())
    parser.feed(text)
    return parser.close()

"""Lightweight Make Data cancellation signal shared by API and raster workers."""

class DatasetBuildCancelled(RuntimeError):
    """A dataset build stopped cooperatively before its final publication."""

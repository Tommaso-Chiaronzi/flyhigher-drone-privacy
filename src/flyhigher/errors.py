class CannotProcess(Exception):
    """A file we refuse to handle. The message completes "Not processed because ..."."""


class NeedsHeight(CannotProcess):
    """A photo that can be handled once the user tells us how high the drone was."""

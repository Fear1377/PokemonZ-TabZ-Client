"""Read the attached game's journal. None means the read could not be verified."""
import tabs_io


def read(completed=False):
    return tabs_io.call("quest_journal", completed)

"""Renders a timeline of a project in a process of its own, for the tests that stop a render halfway: the project
folder and the timeline's name are its arguments. It says when it starts and when it has finished."""
import sys

from syntheticMedia import newRoots, tools
from videoEdit import cutReview
from videoEdit.projectContext import ProjectContext

print("rendering", flush=True)
cutReview.renderCut(ProjectContext(tools, newRoots(), sys.argv[1]), sys.argv[2], None, None, None)
print("finished", flush=True)

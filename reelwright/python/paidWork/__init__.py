"""Work that a paid service on another machine is asked for by name: sounds, words and pictures by ElevenLabs. Any server of
this repository can use it; it needs nothing of reelwright's own.

  service = ElevenLabs(project, tool)               one caller's calls, each reserved in the ledger before it is made
  makePicture(service, prompt, model, settings)     a picture as a file with its record, bought once
  service.ledger                                    what was spent, and the limits a call, a project and a month

Everything a call buys is sent out of this machine to be made: the caller's own tool says so before it is asked."""
from paidWork.elevenLabs import ElevenLabs
from paidWork.ledger import Ledger, PaidWorkError
from paidWork.pictures import makePicture, modelsOfPictures

__all__ = ["ElevenLabs", "Ledger", "PaidWorkError", "makePicture", "modelsOfPictures"]

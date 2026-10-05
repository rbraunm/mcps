import sys

import matplotlib
import soundfile

matplotlib.use("Agg")
import matplotlib.pyplot as plt

outputPath, entries = sys.argv[1], [entry.split("=", 1) for entry in sys.argv[2:]]
figure, axes = plt.subplots(len(entries), 1, figsize=(14, 3 * len(entries)), squeeze=False)
for axis, (title, path) in zip(axes[:, 0], entries):
  audio, rate = soundfile.read(path)
  axis.specgram(audio + 1e-12, NFFT=2048, Fs=rate, noverlap=1536, cmap="magma", vmin=-130)
  axis.set_ylim(0, 8000)
  axis.set_title(title)
  axis.set_ylabel("Hz")
figure.tight_layout()
figure.savefig(outputPath, dpi=70)

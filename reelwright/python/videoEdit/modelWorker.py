"""The process that runs the models of the perception tools: started by modelRunner.py when a model is first needed,
ended when none was asked for in a while, so that nothing of it stays on the graphics card. It reads one job after
another from its standard input and answers each on its standard output, a job and an answer each being a pickled
(name, arguments) or (whether it was done, result) behind its length in eight bytes. Only its parent talks to it.

One model is on the card at a time. Every model runs in 32-bit floats unless it is named in halfPrecision, without any
random choice, so that the same input gives the same answer on one machine."""
import os
import pickle
import struct
import sys

import numpy

halfPrecision = ("transcribe",)
held = {}


def loadedFor(job, make):
  """What a job's make returns for its model, kept until another job's model is wanted."""
  if job not in held:
    release()
    held[job] = make()
  return held[job]


def release():
  import gc

  import torch
  held.clear()
  gc.collect()
  if torch.cuda.is_available():
    torch.cuda.empty_cache()


def device():
  import torch
  return "cuda" if torch.cuda.is_available() else "cpu"


def kindFor(job):
  import torch
  return torch.float16 if job in halfPrecision and device() == "cuda" else torch.float32


def requireRoom(model):
  """Stops, saying how much is missing, where the card has less memory free than a model was measured to need. The card's
  own tool is asked: PyTorch tells what Windows would lend this process, which is all of the card, and a model that
  is then moved in and out of the machine's memory works a hundred times slower and says nothing."""
  import subprocess

  import torch
  if not torch.cuda.is_available():
    return
  told = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True,
    stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
  free = int(told.stdout.split()[torch.cuda.current_device()])
  if free < model["memory"]:
    raise MemoryError(f"it needs {model['memory']} MB of the graphics card's memory, and {free} MB are free; close what else "
      "uses the card, or ask again when it is done")


def pretrained(job, model, modelClass, processorClass=None, **more):
  """(a model of the hub at its pinned revision, on the device and set to answer, its processor)."""
  where = {"revision": model["revision"], "cache_dir": model["folder"]}

  def make():
    requireRoom(model)
    network = modelClass.from_pretrained(model["name"], **where, dtype=kindFor(job), **more).to(device()).eval()
    return network, None if processorClass is None else processorClass.from_pretrained(model["name"], **where)
  return loadedFor(job, make)


def pillowed(pictures):
  from PIL import Image
  return [Image.fromarray(picture) for picture in pictures]


def batches(items, size):
  return [items[place:place + size] for place in range(0, len(items), size)]


def separate(model, samples):
  """[part, sample, 2] of a sound [sample, 2] at 44100 a second, in the order drums, bass, other, vocals. It is taken in
  windows of ten seconds that overlap by two, faded into each other, as the model was trained on stretches of that
  order."""
  import torch
  from torchaudio.models import hdemucs_high

  def make():
    requireRoom(model)
    network = hdemucs_high(sources=["drums", "bass", "other", "vocals"])
    network.load_state_dict(torch.load(model["file"], map_location="cpu", weights_only=True))
    return network.to(device()).eval()
  network = loadedFor("separate", make)
  sound = torch.from_numpy(samples.T.copy())
  middle, spread = sound.mean(0).mean(), sound.mean(0).std().clamp(min=1e-6)
  sound = (sound - middle) / spread
  window, lap, count = 441000, 88200, sound.shape[1]
  parts, weight = torch.zeros(4, 2, count), torch.zeros(count)
  slope = torch.linspace(0, 1, lap + 2)[1:-1]
  for start in range(0, max(1, count - lap), window - lap):
    piece = sound[:, start:start + window]
    share = torch.ones(piece.shape[1])
    if start > 0:
      share[:lap] = slope[:len(share[:lap])]
    if start + window < count:
      share[-lap:] = torch.minimum(share[-lap:], slope.flip(0))
    padded = torch.nn.functional.pad(piece, (0, window - piece.shape[1]))
    with torch.inference_mode():
      found = network(padded[None].to(device()))[0].cpu()[..., :piece.shape[1]]
    parts[..., start:start + piece.shape[1]] += found * share
    weight[start:start + piece.shape[1]] += share
  return (parts / weight.clamp(min=1e-6) * spread).permute(0, 2, 1).numpy()


def transcribe(model, samples, language):
  """[{"start", "end", "text"}] of the words said or sung in a sound at 16000 a second, a line each."""
  import torch
  from transformers import WhisperForConditionalGeneration, WhisperProcessor
  network, processor = pretrained("transcribe", model, WhisperForConditionalGeneration, WhisperProcessor)
  isLong = len(samples) > 30 * 16000
  features = processor(samples, sampling_rate=16000, return_tensors="pt", return_attention_mask=True,
    **({"truncation": False, "padding": "longest"} if isLong else {}))
  told = network.generate(features.input_features.to(device(), kindFor("transcribe")),
    attention_mask=features.attention_mask.to(device()), task="transcribe", return_timestamps=True, return_segments=True,
    condition_on_prev_tokens=False, do_sample=False, num_beams=1, temperature=0.0, no_speech_threshold=0.6, logprob_threshold=-1.0,
    **({} if language is None else {"language": language}))
  return [{"start": float(line["start"]), "end": float(line["end"]), "text": processor.decode(line["tokens"], skip_special_tokens=True).strip()}
    for line in told["segments"][0]]


def align(model, samples, words):
  """[(start, end, sureness)] of known words, in their order, in a sound at 16000 a second; None for a word with nothing
  in it to say. Between any two words anything may be heard at no cost, so words the list lacks do not drag the
  others along. The sureness is the mean probability the recognizer gives the word's own letters where they were
  laid."""
  import torch
  import torchaudio.functional
  from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
  network, processor = pretrained("align", model, Wav2Vec2ForCTC, Wav2Vec2Processor)
  letters = processor.tokenizer.get_vocab()
  heard = []
  window, lap = 30 * 16000, 2 * 16000
  for start in range(0, max(1, len(samples) - lap), window - 2 * lap):
    begin, end = max(0, start - (lap if start else 0)), min(len(samples), start + window)
    piece = samples[begin:end]
    values = processor(piece, sampling_rate=16000, return_tensors="pt").input_values.to(device())
    with torch.inference_mode():
      logits = torch.log_softmax(network(values).logits[0].float(), -1).cpu()
    heard.append((begin / 16000, end / 16000, logits))
  step = 0.02
  count = int(len(samples) / 16000 / step) + 1
  whole = torch.full((count, len(letters)), -20.0)
  whole[:, processor.tokenizer.pad_token_id] = 0.0
  for place, (begin, end, logits) in enumerate(heard):
    times = begin + (torch.arange(len(logits)) + 0.5) * (end - begin) / len(logits)
    low = 0 if place == 0 else begin + lap / 16000
    high = end if place == len(heard) - 1 else end - lap / 16000
    inside = (times >= low) & (times < high)
    whole[(times[inside] / step).long().clamp(max=count - 1)] = logits[inside]
  whole = torch.cat([whole, torch.zeros(count, 1)], 1)
  anything = whole.shape[1] - 1
  spelled = [[letters[letter] for letter in word.upper() if letter in letters and letter not in "|"] for word in words]
  tokens, owners = [anything], [-1]
  for number, spelling in enumerate(spelled):
    tokens += spelling
    owners += [number] * len(spelling)
    if spelling:
      tokens.append(anything)
      owners.append(-1)
  if len(tokens) == 1:
    return [None] * len(words)
  if len(tokens) + 2 > count:
    raise ValueError(f"{len(words)} words are more than {len(samples) / 16000:.1f} seconds of sound can hold")
  path, scores = torchaudio.functional.forced_align(whole[None], torch.tensor([tokens]), blank=processor.tokenizer.pad_token_id)
  spans = torchaudio.functional.merge_tokens(path[0], scores[0].exp(), blank=processor.tokenizer.pad_token_id)
  found = [None] * len(words)
  for owner, span in zip(owners, spans):
    if owner >= 0:
      start, end, total, frames = found[owner] or (span.start, span.end, 0.0, 0)
      length = span.end - span.start
      found[owner] = (start, span.end, total + float(span.score) * length, frames + length)
  return [None if one is None else (one[0] * step, one[1] * step, one[2] / one[3]) for one in found]


def hear(model, samples, descriptions):
  """[description, frame] of how likely each description is of what sounds, a frame every 40 ms, for a sound at 48000 a
  second."""
  import torch
  from transformers import PeAudioFrameLevelModel, PeAudioProcessor
  network, processor = pretrained("hear", model, PeAudioFrameLevelModel, PeAudioProcessor)
  found = []
  for piece in batches(samples, 30 * 48000):
    padded = numpy.pad(piece, (0, max(0, 48000 - len(piece))))
    given = processor(audio=[padded], text=descriptions, return_tensors="pt", sampling_rate=48000, padding=True).to(device())
    with torch.inference_mode():
      likely = torch.sigmoid(network(**given).logits_audio_text[0].float()).cpu().numpy()
    found.append(likely[:, :-(-len(piece) // 1920)])
  return numpy.concatenate(found, 1)


def hearAlike(model, samples, descriptions):
  """(an embedding a second of a sound at 48000 a second, an embedding of each description, the scale and the shift that
  make the two's product a likelihood)."""
  import torch
  from transformers import PeAudioFrameLevelModel, PeAudioProcessor
  network, processor = pretrained("hear", model, PeAudioFrameLevelModel, PeAudioProcessor)
  seconds, texts = [], None
  for piece in batches(samples, 30 * 48000) or [samples]:
    padded = numpy.pad(piece, (0, max(0, 48000 - len(piece))))
    given = processor(audio=[padded], text=descriptions or ["a sound"], return_tensors="pt", sampling_rate=48000, padding=True).to(device())
    with torch.inference_mode():
      told = network(**given)
    frames = told.audio_embeds[0].float().cpu().numpy()[:max(1, -(-len(piece) // 1920))]
    seconds += [frames[place:place + 25].mean(0) for place in range(0, len(frames), 25)]
    texts = told.text_audio_embeds.float().cpu().numpy()
  return numpy.array(seconds), texts, float(network.text_audio_logit_scale), float(network.text_audio_logit_bias)


def detect(model, pictures, descriptions, least):
  """Per picture, [(description, sureness, left, top, right, bottom in shares of the picture)] of the things found."""
  import torch
  from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
  network, processor = pretrained("detect", model, AutoModelForZeroShotObjectDetection, AutoProcessor)
  asked = ". ".join(descriptions) + "."
  found = []
  for batch in batches(pillowed(pictures), 2):
    given = processor(images=batch, text=[asked] * len(batch), return_tensors="pt", padding=True).to(device())
    with torch.inference_mode():
      told = network(**given)
    for picture, one in zip(batch, processor.post_process_grounded_object_detection(told, given.input_ids, threshold=least,
        text_threshold=least, target_sizes=[picture.size[::-1] for picture in batch])):
      labels = one.get("text_labels", one["labels"])
      width, height = picture.size
      found.append([(label, float(score), box[0] / width, box[1] / height, box[2] / width, box[3] / height)
        for label, score, box in zip(labels, one["scores"], one["boxes"].tolist()) if label in descriptions])
  return found


def read(model, pictures):
  """Per picture, [(text, sureness, left, top, right, bottom in shares of the picture)] of the lines of text in it."""
  import torch
  from transformers import AutoImageProcessor, AutoModelForTextRecognition
  from transformers.models.pp_ocrv6_medium_det.modeling_pp_ocrv6_medium_det import PPOCRV6MediumDetForObjectDetection

  def make():
    requireRoom(model)
    finder, reader = model["finder"], model["reader"]
    where = lambda one: {"revision": one["revision"], "cache_dir": model["folder"]}
    return (PPOCRV6MediumDetForObjectDetection.from_pretrained(finder["name"], **where(finder)).to(device()).eval(),
      AutoImageProcessor.from_pretrained(finder["name"], **where(finder)),
      AutoModelForTextRecognition.from_pretrained(reader["name"], **where(reader)).to(device()).eval(),
      AutoImageProcessor.from_pretrained(reader["name"], **where(reader)))
  finder, finding, reader, reading = loadedFor("read", make)
  found = []
  for picture in pillowed(pictures):
    given = finding(images=picture, return_tensors="pt").to(device())
    with torch.inference_mode():
      told = finder(**given)
    lines = []
    places = finding.post_process_object_detection(told, target_sizes=given["target_sizes"])[0]
    for corners in places["boxes"]:
      corners = torch.as_tensor(corners).reshape(-1, 2).float().cpu().numpy()
      (left, top), (right, bottom) = corners.min(0), corners.max(0)
      left, top, right, bottom = max(0, int(left)), max(0, int(top)), min(picture.width, int(right) + 1), min(picture.height, int(bottom) + 1)
      if right - left < 4 or bottom - top < 4:
        continue
      cut = reading(images=picture.crop((left, top, right, bottom)), return_tensors="pt").to(device())
      with torch.inference_mode():
        said = reading.post_process_text_recognition(reader(**cut))[0]
      if said["text"].strip():
        lines.append((said["text"].strip(), float(said["score"]), left / picture.width, top / picture.height,
          right / picture.width, bottom / picture.height))
    found.append(sorted(lines, key=lambda line: (round(line[3], 2), line[2])))
  return found


def depth(model, pictures):
  """[picture, 72, 128] of how near each place is, 0 the farthest of its picture and 1 the nearest."""
  import torch
  from transformers import AutoImageProcessor, AutoModelForDepthEstimation
  network, processor = pretrained("depth", model, AutoModelForDepthEstimation, AutoImageProcessor)
  found = []
  for batch in batches(pillowed(pictures), 4):
    given = processor(images=batch, return_tensors="pt").to(device())
    with torch.inference_mode():
      near = network(**given).predicted_depth.float()
    near = torch.nn.functional.interpolate(near[:, None], (72, 128), mode="area")[:, 0].cpu().numpy()
    low, high = near.min((1, 2), keepdims=True), near.max((1, 2), keepdims=True)
    found.append((near - low) / numpy.maximum(high - low, 1e-6))
  return numpy.concatenate(found).astype(numpy.float32)


def look(model, pictures, texts):
  """(an embedding of each picture, an embedding of each text, the scale and shift that make the two's product a
  likelihood), the embeddings of length 1."""
  import torch
  from transformers import AutoModel, AutoProcessor
  network, processor = pretrained("look", model, AutoModel, AutoProcessor)
  seen, said = [], []
  unit = lambda told: torch.nn.functional.normalize(told if isinstance(told, torch.Tensor) else told.pooler_output, dim=-1).float().cpu().numpy()
  with torch.inference_mode():
    for batch in batches(pillowed(pictures), 8):
      seen.append(unit(network.get_image_features(**processor(images=batch, return_tensors="pt").to(device()))))
    for batch in batches(texts, 16):
      # The model was trained on texts filled up to 64 tokens in small letters.
      said.append(unit(network.get_text_features(**processor(text=[text.lower() for text in batch], padding="max_length",
        max_length=64, truncation=True, return_tensors="pt").to(device()))))
  empty = numpy.zeros((0, network.config.vision_config.hidden_size), numpy.float32)
  return (numpy.concatenate(seen) if seen else empty, numpy.concatenate(said) if said else empty,
    float(network.logit_scale.exp()), float(network.logit_bias))


def liken(model, pictures, cells):
  """(an embedding of each picture as a whole, and, with cells, one of each place of it as [picture, row, column,
  number]), of length 1: what a thing is and how it is made up, little moved by light or place."""
  import torch
  from transformers import AutoImageProcessor, AutoModel
  network, processor = pretrained("liken", model, AutoModel, AutoImageProcessor)
  mean, spread = (torch.tensor(getattr(processor, name)).view(1, 3, 1, 1) for name in ("image_mean", "image_std"))
  wholes, places = [], []
  for batch in batches(list(pictures), 8):
    # Every picture of a batch has one size, whose sides are multiples of 14, a patch of the model.
    values = (torch.from_numpy(numpy.array(batch)).permute(0, 3, 1, 2).float() / 255 - mean) / spread
    with torch.inference_mode():
      told = network(pixel_values=values.to(device())).last_hidden_state.float()
    wholes.append(torch.nn.functional.normalize(told[:, 0], dim=-1).cpu().numpy())
    if cells:
      patches = torch.nn.functional.normalize(told[:, 1 + network.config.num_register_tokens:], dim=-1)
      places.append(patches.reshape(len(batch), values.shape[2] // 14, values.shape[3] // 14, -1).half().cpu().numpy())
  return numpy.concatenate(wholes), numpy.concatenate(places) if cells else None


def speak(model, text):
  """A text spoken, as samples at 48000 a second."""
  import torch
  from huggingface_hub import hf_hub_download
  from safetensors.torch import load_file
  from scipy import signal
  from transformers import AutoProcessor, GradiumPhononTTSForConditionalGeneration
  network, processor = pretrained("speak", model, GradiumPhononTTSForConditionalGeneration, AutoProcessor)
  voice = load_file(hf_hub_download(model["name"], "default-voice.safetensors", revision=model["revision"], cache_dir=model["folder"]))["speaker_wavs"][0].T.float()
  spoken = []
  for part in processor.split_text(text):
    asked = [{"role": "user", "content": [{"type": "audio"}, {"type": "text", "text": part}]}]
    given = processor.apply_chat_template(asked, tokenize=True, return_dict=True, add_generation_prompt=True, processor_kwargs={"audio_prompt_latents": [voice]}).to(network.device)
    torch.manual_seed(0)
    with torch.inference_mode():
      told = network.generate(**given)
    sound = processor.decode(told.audio_latents, told.audio_latents_mask)
    spoken.append(torch.as_tensor(sound[0] if isinstance(sound, (list, tuple)) else sound).reshape(-1).float().cpu().numpy())
  return signal.resample_poly(numpy.concatenate(spoken), 2, 1).astype(numpy.float32)


jobs = {function.__name__: function for function in (separate, transcribe, align, hear, hearAlike, detect, read, depth, look, liken,
  speak)}


def message(stream):
  head = stream.read(8)
  return None if len(head) < 8 else pickle.loads(stream.read(struct.unpack("<Q", head)[0]))


def answer(stream, told):
  body = pickle.dumps(told, protocol=5)
  stream.write(struct.pack("<Q", len(body)))
  stream.write(body)
  stream.flush()


def main():
  asked, answered = sys.stdin.buffer, os.fdopen(os.dup(sys.stdout.fileno()), "wb")
  # What a library prints goes to the error stream: the output is the answers' alone.
  os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
  while (told := message(asked)) is not None:
    name, arguments = told
    try:
      import torch
      torch.manual_seed(0)
      answer(answered, (True, jobs[name](**arguments)))
    except Exception as error:
      release()
      missing = isinstance(error, ImportError)
      answer(answered, (False, ("missing" if missing else "failed", f"{type(error).__name__}: {error}")))


if __name__ == "__main__":
  main()

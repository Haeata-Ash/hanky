# hanky: A CLI Application For Generating Anki Decks

Hanky is an extendable cli tool which reads flash cards from files, transforms them, then adds them to
Anki.

For example, a single hanky pipeline might:

1. use computer vision to pull highlighted words from a printed French text, then
2. translate each word and its sentence to English using a translation service, then
3. generate spoken French audio of the sentence with a text-to-speech service,

turning class texts into rich flash cards with native speech and examples.

Checkout the [computer vision pipeline demo](https://github.com/Haeata-Ash/hanky/blob/main/demo/highlight_words/demo_highlight_words.py) for the complete example.


*Hanky is not affiliated or associated with the [Anki application/org](https://apps.ankiweb.net/).*

## Table of Contents

- [Installation](#installation)
- [Quickstart](#quickstart)
- [Configuration](#configuration)
- [Adding cards while Anki is open](#adding-cards-while-anki-is-open)
- [Card Processors & Pipelines](#card-processors--pipelines)
  - [The processor contract](#the-processor-contract)
  - [Pipelines with multiple processors](#pipelines-with-multiple-processors)
  - [Attaching media](#attaching-media)
- [Custom extractors](#custom-extractors)
- [Loading from non-file sources](#loading-from-non-file-sources)
- [Examples](#examples)
- [CLI Reference](#cli-reference)
- [Contributing](#contributing)
- [Development](#development)
- [Publishing](#publishing-for-me)

## Installation

```sh
pip install hanky
```

## Quickstart

You extend hanky in your own python script, `my_script.py`, by writing functions called **card processors**. These functions contain the logic to transform cards. Hanky then handles the cli interface, calling your processors, and finally adding the cards to anki.

To illustrate what this looks like, we will create a simple hanky script which ensures all the text on a card is lower case.


See [Card Processors & Pipelines](#card-processors--pipelines) or the [demo folder](/demo/) for more complex, real world examples.

```python
# my_script.py
from hanky import HankyPipeline


# instantiate the hanky app, creating cards with the "basic" model
hanky = HankyPipeline("basic")


@hanky.card_processor(required_fields=[])
def lowercase_card(card: dict):
    """Lower-case the text on every field of the card."""
    return {field: value.lower() for field, value in card.items()}


# run the hanky cli application by running this python file, for example:
#   python3 my_script.py pipe words.csv --into english::vocab
hanky.run()

```

### Running your hanky script

You run a hanky script like you would any other python script. 

Given **words.csv**:

```csv
Front,Back
Serendipity,A Pleasant Surprise
Ephemeral,Lasting A VERY Short Time
```


We would run our new script like so

```sh
python3 my_script.py pipe words.csv --into english::vocab
```

Here we tell hanky to **pipe** each word in `words.csv` through our `card_processors`, **transforming** each line of the csv with the `lowercase_card`, before finally adding each card, of note type `basic` (the model we gave to the pipeline), into the anki deck `english::vocab`.

This would leave us with a **english::vocab** deck containing the following cards:

| Front | Back |
| --- | --- |
| serendipity | a pleasant surprise |
| ephemeral | lasting a very short time |



> **Note:** hanky only *adds* cards, media, and decks. The Anki **models/note types**
> you load into must already exist in your collection. Create them in Anki's UI
> first. See [Adding a Note Type](https://docs.ankiweb.net/editing.html#adding-a-note-type).

Cards that look like mistakes are reported as failed instead of being added: those with
a blank first field, a missing or unknown field, no cloze deletion in a cloze note type,
or a cloze deletion where it isn't supported.


## Configuration

Configure Hanky via a configuration file or via a configuration object. 

**You will only need configuration if:**

- you use the default loader, and you do not use the default Anki profile (`User 1`) or you are on Windows
- you use [`AnkiConnectLoader`](#adding-cards-while-anki-is-open), and you have changed the add-on's address or set an API key


#### 1. Via TOML file at `~/.config/hanky/hanky.toml`:

```toml
# Path to the Anki collection (the sqlite db Anki stores cards in).
# Required only if you do NOT use the default profile, "User 1"
# or you use Windows.
# Defaults:
#   Linux:  ~/.local/share/Anki2/User 1/collection.anki2
#   macOS:  ~/Library/Application Support/Anki2/User 1/collection.anki2
ANKI_DB_PATH = "~/.local/share/Anki2/User 1/collection.anki2"

# Check whether another process (e.g. Anki itself) is using the collection
# before opening it. Default: true. Disabling this risks database corruption.
DO_SAFETY_CHECK = true

# Allow cards whose fields duplicate an existing card. Default: false.
ALLOW_DUPLICATES = false

# Where hanky writes backups of the collection.
# Default: ~/.local/share/hanky/backups
BACKUP_FOLDER = "~/.local/share/hanky/backups"

# Where the AnkiConnect add-on is listening. Only used by AnkiConnectLoader.
# Default: http://127.0.0.1:8765
ANKI_CONNECT_URL = "http://127.0.0.1:8765"

# The apiKey in the add-on's settings, if you set one. Default: empty.
ANKI_CONNECT_API_KEY = ""
```

#### 2. A `Config` object passed to `HankyPipeline(...)`

The object takes precedence over the file. 

```python
from hanky import HankyPipeline, Config

hanky = HankyPipeline("basic", config=Config(ALLOW_DUPLICATES=True))
```

## Adding cards while Anki is open

A pipeline puts cards into Anki with a **loader**. There are two:

| | `DirectLoader` (default) | `AnkiConnectLoader` |
| --- | --- | --- |
| Anki must be | closed | open |
| Adds cards to | the collection at `ANKI_DB_PATH` | whichever profile is open |
| Backup before a command line run | yes | **no** |
| Needs | nothing else | the [AnkiConnect](https://github.com/FooSoft/anki-connect) add-on |

Other than the limit on media size below, the same card gets the same result with either
one. To use AnkiConnect:

1. In Anki, choose Tools → Add-ons → Get Add-ons, enter the code from
   [AnkiConnect's page](https://ankiweb.net/shared/info/2055492159), then restart
   Anki. If you already have it, update it: hanky needs a release with version 1 of
   its API.
2. Give your pipeline the loader:

```python
from hanky import AnkiConnectLoader, HankyPipeline

hanky = HankyPipeline("basic", loader=AnkiConnectLoader())
```

The loader uses `ANKI_CONNECT_URL` and `ANKI_CONNECT_API_KEY` from your
[configuration](#configuration), unless you pass it a `url` or `api_key`:

```python
AnkiConnectLoader(url="http://192.168.1.20:8765", api_key="...")
```

`ANKI_DB_PATH`, `DO_SAFETY_CHECK` and `BACKUP_FOLDER` don't apply to it.

Things to know before you use it:

- **No backup is made.** You can make one in Anki with File → Create Backup.
- **Cards go to the profile that is open.** A command line run prints its name first.
- **Media can be up to about 12 MB per file.** A card with a larger file fails.
- **A load stops if hanky loses Anki partway**, for example because you closed Anki or
  switched profile. `LoadInterruptedError` is raised, with the results so far in its
  `report`. If a card was being added at that moment it is reported as one that *may
  have been added*, so check for it in Anki. Running the same file again is safe,
  since cards that were added are skipped as duplicates, unless you have set
  `ALLOW_DUPLICATES`. Media may be left behind without a card: Tools → Check Media
  finds it.
- **`session()` isn't available**, as there is no collection for hanky to open.

The plain `hanky` command has no script to choose a loader in, so it always uses
`DirectLoader`.

## Card Processors & Pipelines

A **card processor** is a Python function that runs on each card *before* it is
added to Anki. You could use one to enrich a card (fetch a translation, generate audio) or
transform it (lower-case a field, render LaTeX).

Multiple processors can be registered on a `HankyPipeline` app to create a pipeline.

### The processor contract

A processor's first parameter is always the `card`; a plain `dict` representing a card's fields. Any parameters after that are automatically picked up from your function's signature and forwarded from the CLI arguments passed via `--args key=value`. A parameter with no default is required while one with a default is optional.

```python
@hanky.card_processor(required_fields=[...])
def my_processor(card: dict, lang):
    ...
```

For example, you might have the same pipeline for different languages, so you would pass in `--args lang=german` or `--args lang=french`, and hanky calls your processor under the hood like so:

```python
my_processor(card, lang="german")
```

`required_fields` defines which fields **must already be present** on the card when this processor runs. Hanky checks this and raises an error if one is missing. It lets a processor declare what an *earlier* step must have produced.


A processor must **return** one of:

- `card`: the (modified) dict, when it adds no media;
- `(card, media)`: a card plus a single [`CardMedia`](#attaching-media);
- `(card, [media, ...])`: a card plus a list of media.

Whatever changes a processor makes to a `card` become visible to every processor
that runs after it.

### Pipelines with multiple processors

If you register more than one processor they form a pipeline. They run in the order you registered them, each receiving the card in the state the previous one returned it. 

This example below builds flash cards for learning french vocabulary as an english speaker. Given a spreadsheet whose only column is `word`:


| Word |
| --- |
| thanks |
| hello |
| ... |
| goodbye |

We want to create flash cards with the french translation/definition, an example sentence (in both french and english), and french speech audio for the example sentence.

The two processors in our pipeline will be:

1. `scrape_translation`: takes an english `word` and scrapes a website to produce a `translation` and an `example`.
2. `add_audio`: takes the `translation` and `example` from step 1 then produces French
   audio.

Note that for brevity the `scrape_wordreference` and `generate_neural_speech` functions are not included. See the [full demo file](https://github.com/Haeata-Ash/hanky/blob/main/demo/scrape/demo_scrape.py) for the complete code.

```python
from hanky import CardMedia, HankyPipeline

def scrape_wordreference(word: str, lang_pair: str) -> tuple[str, str]:
    ...

def generate_neural_speech(utf_8_str: str, voice: str) -> bytes:
    ...

hanky = HankyPipeline("lang-vocab")

# Stage 1: requires `word` (this comes straight from the csv), produces `translation` + `example`.
@hanky.card_processor(required_fields=["word"])
def scrape_translation(card: dict):
    translation, example = scrape_wordreference(card["word"], "enfr")
    card["translation"] = translation
    card["example"] = example
    return card

# Stage 2: requires `translation` (from stage 1), attaches audio media.
@hanky.card_processor(required_fields=["translation"])
def add_audio(card: dict):
    speech = generate_neural_speech(card["translation"], voice="Lea")
    audio = CardMedia(speech, ".mp3")
    card["translation-audio"] = audio.media_ref
    return card, [audio]

hanky.run()
```

Then we would run the script like normal. `python3 my_script.py pipe words.xlsx --into french::vocab`

> Note that this pipeline was created with the *lang-vocab* model rather than *basic*. That means we are assuming that a model called *lang-vocab* has already been created in the anki ui. See the [Anki documentation for adding a note type](https://docs.ankiweb.net/editing.html#adding-a-note-type) to learn how this is done.


### Attaching media

Anki handles media seperately to flash cards, so Hanky does as well. 

To add audio (or other media), you create `CardMedia` objects, add a reference to the media via `.media_ref` onto your card before finally returning the `CardMedia` object from the processor. 

The `CardMedia` objects are created from raw bytes and a file extension `CardMedia(audio_bytes, ".mp3")`or from an existing file `CardMedia.from_file("my_sound_file.mp3")`.

```python
audio = CardMedia(mp3_bytes, ".mp3")
card["Speech"] = audio.media_ref
return card, [audio]
```

`media_ref` is how anki knows where the media should go, so it must be placed somewhere on the card. Hanky will make sure that the data will end up in Anki's media store.

Supported media is currently only audio: `.mp3`, `.oga`, `.opus`, `.wav`, `.weba`, `.aac`. 

## Custom extractors

To load formats beyond CSV/JSON, register an **extractor** against a file extension. An
extractor takes an open file object and yields one `dict` per card.

```python
import pandas

def excel_extractor(f_obj):
    df = pandas.read_excel(f_obj)
    for _, row in df.iterrows():
        yield row.to_dict()

# is_text=False because .xlsx must be opened in binary mode
hanky.register_extractor(".xlsx", excel_extractor, is_text=False)
```

> Extractors used to be called loaders. `register_loader`, `get_loader` and
> `loaders` still work but are deprecated, and will be removed in 1.0. Use
> `register_extractor`, `get_extractor` and `extractors` instead.

## Loading from non-file sources

The CLI loads cards from files, but you can also build cards in your own script
and add them by calling `import_from_source` directly. It takes any iterable of dicts,
one dict per card, so the source can be a list, a generator, rows from an API,
or anything else.

```python
import random

from hanky import HankyPipeline

DICTIONARY = {
    "ephemeral": "lasting for a very short time",
    "serendipity": "the occurrence of happy events by chance",
    "petrichor": "the smell of rain falling on dry ground",
    "lucid": "expressed clearly and easy to understand",
    "gregarious": "fond of the company of others; sociable",
    # ...
}

hanky = HankyPipeline("basic")


def random_word_cards(n):
    for word in random.sample(list(DICTIONARY), n):
        yield {"Front": word, "Back": DICTIONARY[word]}


# add 20 cards straight from the generator, with no file involved
report = hanky.import_from_source(random_word_cards(20), "english::vocab")
print(f"Added {report.added}, skipped {report.skipped}, failed {report.failed}.")
```

`import_from_source` runs the same processor pipeline as the CLI and returns a
`LoadReport` with counts of the cards that were added, skipped, and failed.

## Examples

Complete, runnable scripts live in the [`demo/`](https://github.com/Haeata-Ash/hanky/tree/main/demo) directory, ordered here
from simplest to most involved. Each demo lives in its own folder with a
`requirements.txt` listing just its dependencies; install them with, e.g.,
`pip install -r demo/scrape/requirements.txt`.

- [`demo_lowercase.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/lowercase/demo_lowercase.py): The minimal example: a single,
  dependency-free processor that lower-cases every field on a card.
- [`demo_random_words.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/random_words/demo_random_words.py): A non-file source: builds
  cards from an in-script word list and adds them with `import_from_source`.
- [`demo_define.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/define/demo_define.py): A single processor that fills the
  back of each card with a dictionary definition of the word on its front,
  looked up offline via WordNet (NLTK).
- [`demo_audio.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/audio/demo_audio.py): Registers a custom `.xlsx` extractor and uses AWS
  Polly to attach text-to-speech audio, choosing the language from a CLI
  argument (`--args lang=french`).
- [`demo_scrape.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/scrape/demo_scrape.py): A two-stage English→French pipeline
  that scrapes a translation and example sentence from WordReference, then
  voices the translation with AWS Polly.
- [`demo_example_sentences.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/example_sentences/demo_example_sentences.py): A three-stage
  English→French pipeline that scrapes a translation from WordReference, asks
  Claude for an example sentence at a given CEFR level, then adds French audio
  for both the word and the sentence with AWS Polly.
- [`demo_highlight_words.py`](https://github.com/Haeata-Ash/hanky/blob/main/demo/highlight_words/demo_highlight_words.py): A
  computer-vision based pipeline which loads a photograph of printed French text you've marked with
  a highlighter pen, and turns every highlighted word or phrase into a flash card with
  the sentence it appeared in as context. 

## CLI Reference

Both the `hanky` command and your own scripts share the same interface:

```
[hanky | python3 my_script.py] <operation> <file|dir> [pattern] [options]
```

Note that cards are created with the model set on the pipeline (`HankyPipeline("my-model")`). 
Since standalone `hanky` command has no script of its own, it uses Anki's built-in 
`Basic` model unless you override it.

**`pipe`**: pipe cards from a single file into a deck:

```
hanky pipe [-h] [-m MODEL] [--into DECK] [--fail-fast] [--dry-run] [-v] [--args K=V ...] file
  file          File to load from (.csv, .json, or a registered extension).
  -m, --model   Override the Anki model/note-type name to create cards with.
  --into        Destination deck. Defaults to the filename without extension.
  --fail-fast   Stop and raise on the first card that can't be added, instead
                of skipping it and reporting it at the end.
  --dry-run     Run card processors and report what would happen, without
                touching your Anki collection (no deck, media, cards, or backup added).
  -v, --verbose Print each card's dictionary after all processors have been run 
                alongside any errors in the final report.
  --args        key=value args forwarded to your card processors (scripts only).
```

**`pipe-dir`**: pipe many files from a directory, deriving deck names from paths:

```
hanky pipe-dir [-h] [-m MODEL] [-r] [--fail-fast] [--dry-run] [-v] [--args K=V ...] dir pattern
  dir              Directory to load from.
  pattern          Glob selecting files, e.g. "*.csv".
  -m, --model      Override the Anki model/note-type name to create cards with.
  -r, --recursive  Also descend into sub-directories.
  --fail-fast      Stop and raise on the first card that can't be added, instead
                   of skipping it and reporting it at the end.
  --dry-run        Run card processors and report what would happen, without
                   touching your Anki collection (no deck, media, cards, or backup added).
  -v, --verbose Print each card's dictionary after all processors have been run 
                alongside any errors in the final report.
  --args           key=value args forwarded to your card processors (scripts only).
```

For example, to load every CSV under `french/` while building deck names from
the folder structure:

```sh
hanky pipe-dir "french/" "*.csv" -r
```

```
french/                        decks created
├── animals.csv          ->    french::animals
├── bodies.csv           ->    french::bodies
└── grammar/
    └── passe_compose.csv ->   french::grammar::passe_compose
```

CSV (`.csv`) and JSON (`.json`) files work with no setup. The column/key names in
your file must match the field names of the Anki model you target.

## Contributing

Pull requests are welcome. For major changes, open an issue first to discuss what
you'd like to change. Please make sure tests pass (`uv run pytest`) before submitting.

## Development

```sh
uv sync                    # install dependencies (incl. dev group)
uv run pytest              # run tests (CI runs Python 3.11, 3.12, 3.13)
uv run ruff format .       # format
uv run ruff check .        # lint
uv run mypy src/hanky      # type check
```

## Publishing (For Me)

If you are not me, please ignore.

Versions come from git tags via hatch-vcs.

1. Tag and push:

   ```sh
   git tag -a 0.3.1 -m "hanky 0.3.1"
   git push origin 0.3.1
   ```

2. CI builds and publishes to PyPI automatically via trusted publishing.

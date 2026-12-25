# Hanky

Hanky moves flash cards from a source into Anki, as an extract, transform, load pipeline.

## Language

**Extractor**:
The part of a pipeline that reads a file of one format and yields cards from it.
_Avoid_: Loader, file loader, reader, parser

**Card processor**:
A user-defined step that transforms or enriches one card between extraction and loading.
_Avoid_: Transformer, handler

**Loader**:
The part of a pipeline that puts finished cards, and their media and decks, into Anki. A pipeline has exactly one.
_Avoid_: Backend, writer, importer

# Changelog

Changes that users of hanky will notice. Each version's section becomes its release notes on GitHub, which shows line breaks as they are, so don't wrap lines.

## Unreleased

## 0.7.0

### Add cards while Anki is open

Pass the new `AnkiConnectLoader` to your pipeline and hanky sends cards to the running Anki app, through the AnkiConnect add-on:

```python
from hanky import AnkiConnectLoader, HankyPipeline

hanky = HankyPipeline("basic", loader=AnkiConnectLoader())
```

The default hasn't changed: without a loader, hanky still opens your collection directly and needs Anki to be closed. No backup is made with AnkiConnect, and cards go to whichever profile is open. The README covers setup and the other limits.

### Some cards now fail instead of being added

These are almost always mistakes in the data. They fail with either loader, even with `ALLOW_DUPLICATES` on:

- a blank first field
- a cloze note type with no cloze deletion
- a cloze deletion in a note type or field that doesn't support it

An empty value (`None`), such as a column missing from a short CSV row or a `null` in JSON, is now written as an empty field. It used to be written as the text "None".

### Renamed: file loaders are now extractors

| Old | New |
| --- | --- |
| `register_loader` | `register_extractor` |
| `get_loader` | `get_extractor` |
| `loaders` | `extractors` |

The old names still work, with a `DeprecationWarning`, and will be removed in 1.0. A `HankyPipeline` subclass that overrides `register_loader` or `get_loader` needs to override the new name instead.

### Fixed: note types with certain field names

Cards always failed if their note type had a field named `col`, `deck_name`, `model_name`, `allow_duplicates` or `prepared`.

### Internal modules moved

Anything you import from `hanky` itself is unaffected. If you import from these undocumented modules, there are no aliases:

- `hanky.fs` is now `hanky.extractors`, and its functions are named after extractors too, such as `json_extractor`. `has_handle` moved to `hanky.loaders.direct.file_handles`.
- `hanky.anki_utils` is now `hanky.loaders.direct.collection`, without `add_card` and `add_media`.

## Earlier versions

See the [commit history](https://github.com/Haeata-Ash/hanky/commits/0.6.1).

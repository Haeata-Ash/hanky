# "Loader" means the part that writes to Anki

Hanky is an extract, transform, load pipeline, but it used "loader" for the functions that read files. Adding AnkiConnect as a second way into Anki meant naming the load step, so we renamed file loaders to **extractors** and gave "loader" to the Anki side (`DirectLoader`, `AnkiConnectLoader`).

We considered calling the new part a "backend", which would have broken nothing and renamed nothing. We chose the ETL names because they describe the whole pipeline consistently, accepting that "loader" changes meaning in a public API.

As a result `register_loader`, `get_loader` and `.loaders` refer to extractors. They are deprecated aliases for `register_extractor`, `get_extractor` and `.extractors`, kept until 1.0.

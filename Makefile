.PHONY: install validate bootstrap-audio build decks test clean

install:
	python -m pip install -r requirements.txt

bootstrap-audio:
	hanzi-anki bootstrap-audio --package decks/chinese-ru.apkg --input cards.tsv --output-dir private/audio

validate:
	hanzi-anki check . --strict

build:
	mkdir -p dist
	find dist -maxdepth 1 -type f -name '*.apkg' -delete
	hanzi-anki build . --output-dir dist --strict

decks: build
	mkdir -p decks
	find decks -maxdepth 1 -type f -name '*.apkg' -delete
	cp dist/*.apkg decks/

test:
	python -m pytest -v

clean:
	find dist -maxdepth 1 -type f -name '*.apkg' -delete

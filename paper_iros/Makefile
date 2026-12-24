# The conference paper. Tables and numbers are regenerated whenever a record
# is newer than they are, so the paper cannot be built from stale figures.
#
#   make          the anonymous build, paper.pdf
#   make named    the signed build, paper-named.pdf
#   make check    fail on undefined references, overfull boxes, Type 3 fonts,
#                 more than eight pages, and numbers from a draft build

RECORDS := $(wildcard ../results/iros/*.json)

paper.pdf: paper.tex references.bib generated/numbers.tex
	latexmk -pdf -interaction=nonstopmode -halt-on-error paper.tex

generated/numbers.tex: $(RECORDS) ../tools/build_iros_tables.py
	python ../tools/build_iros_tables.py

named: generated/numbers.tex
	latexmk -pdf -interaction=nonstopmode -halt-on-error -jobname=paper-named \
	  -pdflatex='pdflatex %O "\def\isnamed{1}\input{%S}"' paper.tex

check: paper.pdf
	@! grep -n "undefined" paper.log | grep -v "Font shape" || (echo "undefined reference"; exit 1)
	@! grep -n "Overfull \\\\hbox" paper.log || (echo "overfull box"; exit 1)
	@! pdffonts paper.pdf | grep -q "Type 3" || (echo "Type 3 font"; exit 1)
	@test `pdfinfo paper.pdf | awk '/Pages/ {print $$2}'` -le 8 || (echo "over eight pages"; exit 1)
	@! grep -q "DRAFT" generated/numbers.tex || (echo "built from draft numbers"; exit 1)
	@echo "checks pass"

clean:
	latexmk -C paper.tex; rm -f paper-named.*

.PHONY: named check clean

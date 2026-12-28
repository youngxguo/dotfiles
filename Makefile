.PHONY: check hooks test test-python test-neovim

unexport GIT_INDEX_FILE GIT_DIR GIT_WORK_TREE

check: hooks test-neovim

hooks:
	pre-commit run --all-files

test: test-python test-neovim

test-python:
	@for test in $$(git ls-files '*_test.py'); do \
		echo "== $$test"; python3 -m unittest "$$test" || exit 1; \
	done
	python3 install.py --verify-idempotent

test-neovim:
	nvim --headless --clean -l neovim/tests/codediff_base.lua
	nvim --headless --clean -l neovim/tests/codediff_wrap.lua

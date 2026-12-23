#!/bin/zsh
# PATH for interactive shells. ~/.zshenv sets the base entries.
[ -n "$ZSH_VERSION" ] || return
typeset -U path

# Add a folder at the front, but only when PATH does not have it yet.
_path_uv=("$HOME"/.local/share/uv/python/cpython-*(N/nOn[1]))
for _path_dir in "$HOME/bin" /usr/local/bin $^_path_uv/bin(N) /opt/homebrew/opt/openjdk@17/bin(N); do
    (( ${path[(Ie)$_path_dir]} )) || path=("$_path_dir" $path)
done
path+=(/Applications/Cursor.app/Contents/Resources/app/bin(N) "$HOME"/.local/share/cursor/bin(N))

# macOS path_helper and package managers can change the order after ~/.zshenv.
# Managed tools in ~/.local/bin must win.
path=("$HOME/.local/bin" $path)
unset _path_uv _path_dir

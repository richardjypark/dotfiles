#!/bin/zsh
# FZF configuration - zsh only
[ -n "$ZSH_VERSION" ] || return

# Use fd or rg for faster file searching (respects .gitignore)
if command -v fd >/dev/null 2>&1; then
  export FZF_DEFAULT_COMMAND='fd --type f --hidden --follow --exclude .git'
  export FZF_CTRL_T_COMMAND="$FZF_DEFAULT_COMMAND"
  export FZF_ALT_C_COMMAND='fd --type d --hidden --follow --exclude .git'
elif command -v rg >/dev/null 2>&1; then
  export FZF_DEFAULT_COMMAND='rg --files --hidden --follow --glob "!.git/*"'
  export FZF_CTRL_T_COMMAND="$FZF_DEFAULT_COMMAND"
fi

export FZF_DEFAULT_OPTS="
  --height=~80%
  --layout=reverse
  --border
  --preview-window 'right,50%,border-left'
  --bind 'ctrl-/:toggle-preview'
  --ansi
"

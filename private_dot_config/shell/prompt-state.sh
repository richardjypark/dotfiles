[[ -n "${ZSH_VERSION:-}" ]] || return 0

autoload -Uz add-zsh-hook

typeset -gx DOTFILES_JJ_PROMPT="${DOTFILES_JJ_PROMPT:-}"
typeset -g _DOTFILES_JJ_ROOT="${_DOTFILES_JJ_ROOT:-}"
typeset -gi _DOTFILES_JJ_STALE="${_DOTFILES_JJ_STALE:-1}"

_dotfiles_sanitize_command_text() {
  emulate -L zsh

  local text="${1-}"
  text="${text//$'\003'/}"
  text="${text//$'\r'/}"
  print -r -- "$text"
}

_dotfiles_command_words() {
  emulate -L zsh

  local command_line
  command_line="$(_dotfiles_sanitize_command_text "$1")"
  reply=("${(z)command_line}")
}

_dotfiles_command_index() {
  emulate -L zsh

  local -a words
  local index token

  _dotfiles_command_words "$1"
  words=("${reply[@]}")

  for (( index = 1; index <= ${#words}; index++ )); do
    token="${words[index]}"
    case "$token" in
      (noglob|nocorrect|builtin|command|time)
        continue
        ;;
      (env)
        continue
        ;;
      (sudo|doas)
        continue
        ;;
      ([[:alpha:]_][[:alnum:]_]*=*)
        continue
        ;;
      (*)
        REPLY="$index"
        return 0
        ;;
    esac
  done

  REPLY=""
  return 1
}

_dotfiles_should_refresh_jj_for_command() {
  emulate -L zsh

  local token="${1-}"
  case "$token" in
    (jj|j|jst|jd|jl|jcmsg|jdmsg|jn|je|jsq|jrb|jf|jp)
      return 0
      ;;
  esac

  return 1
}

_dotfiles_jj_clear() {
  emulate -L zsh

  _DOTFILES_JJ_ROOT=""
  _DOTFILES_JJ_STALE=0
  unset DOTFILES_JJ_PROMPT
}

_dotfiles_jj_within_cached_root() {
  emulate -L zsh

  [[ -n "$_DOTFILES_JJ_ROOT" ]] || return 1
  case "${PWD:A}" in
    ($_DOTFILES_JJ_ROOT|$_DOTFILES_JJ_ROOT/*)
      return 0
      ;;
  esac
  return 1
}

_dotfiles_jj_refresh() {
  emulate -L zsh

  (( $+commands[jj] )) || {
    _dotfiles_jj_clear
    return 0
  }

  local repo_root label
  repo_root="$(command jj root --ignore-working-copy 2>/dev/null)" || {
    _dotfiles_jj_clear
    return 0
  }

  if [[ "$repo_root" == "$_DOTFILES_JJ_ROOT" && $_DOTFILES_JJ_STALE -eq 0 ]]; then
    return 0
  fi

  label="$(command jj log --no-graph --ignore-working-copy -r @ -T 'if(bookmarks, bookmarks.join(","), change_id.shortest())' 2>/dev/null)" || {
    _DOTFILES_JJ_ROOT="$repo_root"
    _DOTFILES_JJ_STALE=0
    unset DOTFILES_JJ_PROMPT
    return 0
  }

  _DOTFILES_JJ_ROOT="$repo_root"
  _DOTFILES_JJ_STALE=0
  export DOTFILES_JJ_PROMPT="jj:${label}"
}

_dotfiles_prompt_state_chpwd() {
  emulate -L zsh

  if _dotfiles_jj_within_cached_root && [[ $_DOTFILES_JJ_STALE -eq 0 ]]; then
    return 0
  fi

  _DOTFILES_JJ_STALE=1
  _dotfiles_jj_refresh
}

_dotfiles_prompt_state_precmd() {
  emulate -L zsh

  if [[ $_DOTFILES_JJ_STALE -ne 0 ]]; then
    _dotfiles_jj_refresh
  fi
}

_dotfiles_prompt_state_preexec() {
  emulate -L zsh

  local cmdline
  local -a words
  local index command_name

  cmdline="$(_dotfiles_sanitize_command_text "$1")"
  _dotfiles_command_words "$cmdline"
  words=("${reply[@]}")
  _dotfiles_command_index "$cmdline" || return 0
  index="$REPLY"
  command_name="${words[index]}"

  if _dotfiles_should_refresh_jj_for_command "$command_name"; then
    _DOTFILES_JJ_STALE=1
  fi
}

_dotfiles_accept_line() {
  emulate -L zsh

  local sanitized
  sanitized="${BUFFER//$'\003'/}"
  sanitized="${sanitized//$'\r'/}"

  if [[ -n "$sanitized" && "$sanitized" != "$BUFFER" ]]; then
    BUFFER="$sanitized"
    CURSOR="${#BUFFER}"
  fi

  zle .accept-line
}

add-zsh-hook chpwd _dotfiles_prompt_state_chpwd
add-zsh-hook precmd _dotfiles_prompt_state_precmd
add-zsh-hook preexec _dotfiles_prompt_state_preexec
zle -N accept-line _dotfiles_accept_line

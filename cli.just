cli_repo := justfile_directory()
cli_src := cli_repo / "cli/c-stack"
cli_bin_dir := "~/.local/bin"

# Symlink the c-stack CLI into cli_bin_dir (default: ~/.local/bin).
cli-install:
    #!/usr/bin/env bash
    set -euo pipefail
    target_dir="{{ cli_bin_dir }}"
    target_dir="${target_dir/#\~/$HOME}"
    link="$target_dir/c-stack"
    slot="{{ cli_bin_dir }}/c-stack"
    mkdir -p "$target_dir"
    if [[ -e "$link" && ! -L "$link" ]]; then
        echo "error     $slot (real file already exists; remove or move it first)" >&2
        exit 1
    fi
    ln -sfn "{{ cli_src }}" "$link"
    echo "installed $slot -> {{ cli_src }}"

# Remove the c-stack CLI symlink if it points into this repository.
cli-uninstall:
    #!/usr/bin/env bash
    set -euo pipefail
    target_dir="{{ cli_bin_dir }}"
    target_dir="${target_dir/#\~/$HOME}"
    link="$target_dir/c-stack"
    slot="{{ cli_bin_dir }}/c-stack"
    if [[ ! -e "$link" && ! -L "$link" ]]; then
        echo "absent    $slot"
        exit 0
    fi
    if [[ ! -L "$link" ]]; then
        echo "skipped   $slot (not a symlink)"
        exit 0
    fi
    resolved=$(readlink -f "$link" || true)
    if [[ "$resolved" != "{{ cli_repo }}"/* ]]; then
        echo "skipped   $slot (links outside repo: $resolved)"
        exit 0
    fi
    rm "$link"
    echo "removed   $slot"

# Show installation state of the c-stack CLI symlink.
cli-list:
    #!/usr/bin/env bash
    set -euo pipefail
    target_dir="{{ cli_bin_dir }}"
    target_dir="${target_dir/#\~/$HOME}"
    link="$target_dir/c-stack"
    slot="{{ cli_bin_dir }}/c-stack"
    if [[ -L "$link" ]]; then
        if [[ ! -e "$link" ]]; then
            printf '%-9s %s -> %s\n' "broken" "$slot" "$(readlink "$link")"
        else
            resolved=$(readlink -f "$link")
            if [[ "$resolved" == "{{ cli_repo }}"/* ]]; then
                printf '%-9s %s -> %s\n' "ok" "$slot" "$resolved"
            else
                printf '%-9s %s -> %s\n' "external" "$slot" "$resolved"
            fi
        fi
    elif [[ -e "$link" ]]; then
        printf '%-9s %s -> %s\n' "occupied" "$slot" "$link"
    else
        printf '%-9s %s\n' "missing" "$slot"
    fi

# Fail if the c-stack CLI symlink is missing, broken, occupied, or external.
cli-status:
    #!/usr/bin/env bash
    set -euo pipefail
    target_dir="{{ cli_bin_dir }}"
    target_dir="${target_dir/#\~/$HOME}"
    link="$target_dir/c-stack"
    slot="{{ cli_bin_dir }}/c-stack"
    if [[ -L "$link" && -e "$link" ]]; then
        resolved=$(readlink -f "$link")
        if [[ "$resolved" == "{{ cli_repo }}"/* ]]; then
            printf '%-9s %s\n' "ok" "$slot"
            exit 0
        fi
        printf '%-9s %s\n' "external" "$slot"
        exit 1
    elif [[ -L "$link" ]]; then
        printf '%-9s %s\n' "broken" "$slot"
        exit 1
    elif [[ -e "$link" ]]; then
        printf '%-9s %s\n' "occupied" "$slot"
        exit 1
    else
        printf '%-9s %s\n' "missing" "$slot"
        exit 1
    fi

# Run unit tests for the c-stack CLI.
cli-test:
    python3 -m unittest discover -s "{{ cli_repo }}/cli/tests" -t "{{ cli_repo }}/cli" -v

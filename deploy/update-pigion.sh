#!/usr/bin/env bash
set -euo pipefail

original_arguments=("$@")
if [[ -n ${PIGION_BOOTSTRAP_SCRIPT:-} ]]; then
  rm -f "${PIGION_BOOTSTRAP_SCRIPT}"
  unset PIGION_BOOTSTRAP_SCRIPT
fi

install_dir=/opt/pigion
data_dir=/var/lib/pigion
environment_file=/etc/pigion.env
service_file=/etc/systemd/system/pigion.service
state_file=${data_dir}/deployed-revision
backup_root=/var/backups/pigion

if [[ ${EUID} -ne 0 ]]; then
  echo "Run this updater with sudo from the Pigion repository." >&2
  exit 1
fi
if [[ ! -f pyproject.toml || ! -f deploy/update_plan.py ]]; then
  echo "Run from the root of the cloned Pigion repository." >&2
  exit 1
fi
if [[ ! -f ${environment_file} ]]; then
  echo "Missing ${environment_file}; run deploy/install-pi.sh first." >&2
  exit 1
fi

repository=$(pwd -P)
git_owner=${SUDO_USER:-root}
plan_only=false
target_name='@{upstream}'
replay_commit=''
while [[ $# -gt 0 ]]; do
  case "$1" in
    --plan-only)
      plan_only=true
      shift
      ;;
    --target)
      target_name=${2:?--target requires a commit or tag}
      shift 2
      ;;
    --replay-commit)
      replay_commit=${2:?--replay-commit requires a commit or tag}
      shift 2
      ;;
    *)
      echo "Usage: sudo bash deploy/update-pigion.sh [--plan-only] [--target REF]" >&2
      echo "       sudo bash deploy/update-pigion.sh --replay-commit REF [--plan-only]" >&2
      exit 1
      ;;
  esac
done

run_git() {
  if [[ ${git_owner} == root ]]; then
    git -C "${repository}" "$@"
  else
    sudo -u "${git_owner}" git -C "${repository}" "$@"
  fi
}

if [[ -n $(run_git status --porcelain) ]]; then
  echo "The repository has uncommitted changes. Commit or stash them before updating." >&2
  exit 1
fi

run_git fetch --prune
target_revision=$(run_git rev-parse "${target_name}")
if [[ -f ${state_file} ]]; then
  current_revision=$(<"${state_file}")
elif [[ -d ${install_dir}/.git ]]; then
  current_revision=$(sudo -u pigion git -C "${install_dir}" rev-parse HEAD)
else
  echo "Cannot determine the deployed revision. Run deploy/install-pi.sh once." >&2
  exit 1
fi

source_revision=$(run_git rev-parse HEAD)
if [[ -z ${replay_commit} && ${source_revision} != "${target_revision}" \
  && ${PIGION_UPDATE_REEXEC:-} != "${target_revision}" ]]; then
  bootstrap_script=$(mktemp)
  run_git show "${target_revision}:deploy/update-pigion.sh" > "${bootstrap_script}"
  chmod 0700 "${bootstrap_script}"
  PIGION_BOOTSTRAP_SCRIPT=${bootstrap_script} PIGION_UPDATE_REEXEC=${target_revision} \
    exec bash "${bootstrap_script}" "${original_arguments[@]}"
fi

if [[ -n ${replay_commit} ]]; then
  replay_revision=$(run_git rev-parse "${replay_commit}^{commit}")
  plan_from=$(run_git rev-parse "${replay_revision}^")
  plan_to=${replay_revision}
  target_revision=${current_revision}
else
  plan_from=${current_revision}
  plan_to=${target_revision}
fi

if [[ -z ${replay_commit} && ${current_revision} == "${target_revision}" ]]; then
  echo "Pigion is already up to date at ${target_revision:0:12}."
  exit 0
fi
if [[ -z ${replay_commit} ]] && \
  ! run_git merge-base --is-ancestor "${current_revision}" "${target_revision}"; then
  echo "The remote update is not a fast-forward from the deployed revision." >&2
  exit 1
fi

plan_directory=$(mktemp -d)
service_stopped=false
cleanup() {
  exit_code=$?
  rm -rf "${plan_directory}"
  if [[ ${exit_code} -ne 0 && ${service_stopped} == true ]]; then
    echo "Update failed; attempting to restart the existing service." >&2
    systemctl start pigion.service || true
  fi
  exit "${exit_code}"
}
trap cleanup EXIT
plan_script=${plan_directory}/update_plan.py
if [[ -n ${replay_commit} ]]; then
  cp "${repository}/deploy/update_plan.py" "${plan_script}"
else
  run_git show "${plan_to}:deploy/update_plan.py" > "${plan_script}"
fi
python3 "${plan_script}" "${repository}" "${plan_from}" "${plan_to}" \
  --field automatic_modules > "${plan_directory}/automatic"
python3 "${plan_script}" "${repository}" "${plan_from}" "${plan_to}" \
  --field summaries > "${plan_directory}/summaries"
python3 "${plan_script}" "${repository}" "${plan_from}" "${plan_to}" \
  --field user_actions > "${plan_directory}/user-actions"
python3 "${plan_script}" "${repository}" "${plan_from}" "${plan_to}" \
  --field reprocess > "${plan_directory}/reprocess"
python3 "${plan_script}" "${repository}" "${plan_from}" "${plan_to}" \
  --field add_env > "${plan_directory}/add-env"
mapfile -t automatic_modules < "${plan_directory}/automatic"
mapfile -t summaries < "${plan_directory}/summaries"
mapfile -t user_actions < "${plan_directory}/user-actions"
mapfile -t reprocess_jobs < "${plan_directory}/reprocess"
mapfile -t add_env_entries < "${plan_directory}/add-env"

echo "Updating ${current_revision:0:12} -> ${target_revision:0:12}"
echo "Automatic modules: ${automatic_modules[*]}"
if [[ ${#reprocess_jobs[@]} -gt 0 ]]; then
  printf 'Reprocess: %s\n' "${reprocess_jobs[@]}"
fi
if [[ ${#add_env_entries[@]} -gt 0 ]]; then
  echo "Environment entries to confirm:"
  for declaration in "${add_env_entries[@]}"; do
    echo "  - ${declaration%%=*}"
  done
fi
for summary in "${summaries[@]}"; do
  echo "Update: ${summary}"
done
if ${plan_only}; then
  if [[ ${#user_actions[@]} -gt 0 ]]; then
    echo "User actions after update:"
    printf '  - %s\n' "${user_actions[@]}"
  else
    echo "No user actions declared."
  fi
  exit 0
fi

if [[ -z ${replay_commit} ]]; then
  run_git merge --ff-only "${target_revision}"
fi

timestamp=$(date -u +%Y%m%dT%H%M%SZ)
backup_dir=${backup_root}/${timestamp}-${current_revision:0:12}
install -d -m 0700 "${backup_dir}"
cp -a "${environment_file}" "${backup_dir}/pigion.env"
installed_dotenv=false
if [[ -f ${install_dir}/.env ]]; then
  cp -a "${install_dir}/.env" "${backup_dir}/installed.env"
  installed_dotenv=true
fi

env_script=${repository}/deploy/update_env.py
for declaration in "${add_env_entries[@]}"; do
  env_key=${declaration%%=*}
  env_default=${declaration#*=}
  current_value=''
  has_current=false
  if current_value=$(python3 "${env_script}" get "${environment_file}" "${env_key}"); then
    has_current=true
  fi

  sensitive=false
  if [[ ${env_key} =~ (KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL) ]]; then
    sensitive=true
  fi
  if ${has_current}; then
    if ${sensitive}; then
      read -r -s -p "${env_key} is set. Enter a replacement or press Enter to keep it: " \
        env_value </dev/tty
      echo >/dev/tty
    else
      read -r -p "${env_key} [${current_value}]: " env_value </dev/tty
    fi
    env_value=${env_value:-${current_value}}
  elif [[ ${env_default} == '$input' ]]; then
    env_value=''
    while [[ -z ${env_value} ]]; do
      if ${sensitive}; then
        read -r -s -p "Enter ${env_key}: " env_value </dev/tty
        echo >/dev/tty
      else
        read -r -p "Enter ${env_key}: " env_value </dev/tty
      fi
    done
  else
    read -r -p "${env_key} [${env_default}]: " env_value </dev/tty
    env_value=${env_value:-${env_default}}
  fi
  python3 "${env_script}" set "${environment_file}" "${env_key}" "${env_value}"
done

systemctl stop pigion.service
service_stopped=true
install -d -m 0700 "${backup_dir}/data"
cp -a "${data_dir}/." "${backup_dir}/data/"

environment_checksum=$(sha256sum "${environment_file}" | cut -d ' ' -f 1)
if [[ -z ${replay_commit} ]]; then
  cp -a "${repository}/." "${install_dir}/"
  if ${installed_dotenv}; then
    cp -a "${backup_dir}/installed.env" "${install_dir}/.env"
  fi
  /opt/pigion/.venv/bin/pip install "${install_dir}"
  chown -R pigion:pigion "${install_dir}" "${data_dir}"
fi

if [[ -z ${replay_commit} ]]; then
  for module in "${automatic_modules[@]}"; do
    case "${module}" in
      application)
        ;;
      python-environment)
        /opt/pigion/.venv/bin/pip install --upgrade pip
        /opt/pigion/.venv/bin/pip install "${install_dir}"
        ;;
      systemd)
        install -m 0644 "${repository}/deploy/pigion.service" "${service_file}"
        systemctl daemon-reload
        ;;
      *)
        echo "Refusing unknown automatic module: ${module}" >&2
        exit 1
        ;;
    esac
  done
fi

for job in "${reprocess_jobs[@]}"; do
  read -r module from_flag status_flag <<< "${job}"
  /opt/pigion/.venv/bin/python -m pigion.reprocess "${module}" \
    "${from_flag}" "${status_flag}" --environment-file "${environment_file}"
done

new_environment_checksum=$(sha256sum "${environment_file}" | cut -d ' ' -f 1)
if [[ ${environment_checksum} != "${new_environment_checksum}" ]]; then
  cp -a "${backup_dir}/pigion.env" "${environment_file}"
  echo "The environment file changed unexpectedly; it was restored. Update stopped." >&2
  exit 1
fi

if [[ -z ${replay_commit} ]]; then
  printf '%s\n' "${target_revision}" > "${state_file}"
  chown pigion:pigion "${state_file}"
fi
systemctl restart pigion.service
service_stopped=false
systemctl --no-pager --full status pigion.service

echo "Backup: ${backup_dir}"
if [[ ${#user_actions[@]} -gt 0 ]]; then
  echo "Required user actions:"
  printf '  - %s\n' "${user_actions[@]}"
else
  echo "No user actions are required."
fi

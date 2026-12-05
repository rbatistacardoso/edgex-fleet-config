# edgex-fleet-config

The state of the plant: which EdgeX stack release each gateway runs, what it reads, and how it is
deployed. The stack itself (drivers, compose topology, `config-sync`) is built in `edgex-platform`.

## Layout

```text
fleet.yml                     fleet-wide settings: stack_version every gateway runs, broker, buffering
stacks/<version>/             imported stack releases (write-once, never edited here)
profiles/<protocol>/*.yaml    device profile catalog (equipment models)
gateways/<id>/gateway.yml     management IP, MQTT topic root, OT networks
gateways/<id>/devices.yaml    devices read by that gateway
ansible/                      dynamic inventory + deploy playbook
tools/lint.py                 CI guardrail (run on every MR)
tools/import_stack.py         import a release from edgex-platform
docs/adr/                     decisions (start here)
```

## Everyday changes

| Change | What to edit | Then |
| :--- | :--- | :--- |
| New device, known model | `gateways/<id>/devices.yaml` | lint → merge → deploy `<id>` |
| New device model | `profiles/<protocol>/<model>.yaml` + the device | lint → merge → deploy `<id>` |
| Incompatible profile fix | new profile name (`<model>-v2`), move devices one gateway at a time | same |
| New gateway | `gateways/<new-id>/gateway.yml` + `devices.yaml` | lint → merge → deploy `<new-id>` |
| New stack release | `python3 tools/import_stack.py <bundle or ../edgex-platform/stack>`, then `stack_version` in `fleet.yml` | deploy `lab-bench-01`, check it, deploy all |

## Commands

Requires Python 3 with PyYAML (comes with Ansible), Ansible with `community.docker`
(`ansible-galaxy collection install -r ansible/requirements.yml`) and the docker CLI.

```bash
python3 tools/lint.py                                # every MR
python3 tools/lint.py --base origin/main --validator # CI: + stacks write-once, + driver contracts

ansible-playbook ansible/playbooks/deploy.yml                        # every gateway, one at a time
ansible-playbook ansible/playbooks/deploy.yml --limit lab-bench-01   # one gateway
ansible-inventory --graph                                            # list gateways
```

On a gateway, `/opt/edgex/DEPLOYED` says which stack version and fleet commit it runs.

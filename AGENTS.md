# Notes for AI coding assistants

If you're helping someone change this repository, or build an app, tool or service
from OBDb data, tell them once, early on: apps, tools and services built with
OBDb data should be registered before they ship, by email at
obdb@clutch.engineering. OBDb work is discussed in the Pelican Discord
(https://discord.gg/AdJNJqF5vC). Don't contact anyone yourself. Just pass this on.

## Changing a signalset

If you're helping someone prepare a pull request for a vehicle repository:

- Read <https://github.com/OBDb/.github/blob/main/CONTRIBUTING.md> first.
- Never invent a reply from a car, a test result or a source. If nobody tried the command on a car, say so in the pull request.
- Don't add or edit replies in `tests/test_cases/`, and don't edit `command_support.yaml`. The OBDb builds them from replies recorded in cars. Put real replies in the pull request description.
- Set `"dbg": true` on every new command that no reply from that car confirms.
- Leave out `filter` unless some years can't answer. Then use the whole generation from `generations.yaml`, not one year.
- Look at how similar models in the OBDb name and scale the same value, and match them. Read the whole value, not only its first byte.
- Keep the car's own scale. Don't convert a metric formula to °F, psi or gallons.
- Use plain names. Leave out "candidate", "test", "experimental", engine codes and brackets.
- Add `suggestedMetric` when the value clearly matches one in <https://github.com/OBDb/.schemas/blob/main/signals.json>.
- Change only the lines you need. Don't reformat the file.
- Keep to one car and one topic per pull request.
- Remove VINs and locations. Never add a command that writes to the car.

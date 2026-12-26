"""The labels that track an issue's state. Run this file to create them."""
import github

# The maintainer adds agent:fix and release. The agent sets the others.
LABELS = {
    "triage:genuine": ("d73a4a", "Triage found a real bug"),
    "triage:needs-info": ("fbca04", "Triage could not confirm the report"),
    "triage:feature-request": ("a2eeef", "Triage found a request for a new feature"),
    "triage:not-a-bug": ("cfd3d7", "Triage found no bug in the plugin"),
    "agent:fix": ("5319e7", "Add this label to let the agent write a fix"),
    "agent:failed": ("b60205", "The agent could not resolve this"),
    "agent:pr": ("0052cc", "The agent opened a pull request"),
    "release": ("0e8a16", "Release a new version when this PR is merged"),
}


def create_all():
    for name, (color, description) in LABELS.items():
        github.ensure_label(name, color, description)


if __name__ == "__main__":
    create_all()
    print("Labels ready: " + ", ".join(LABELS))

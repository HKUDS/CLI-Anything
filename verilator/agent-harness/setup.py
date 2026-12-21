"""Setup script for cli-anything-verilator."""

from setuptools import find_namespace_packages, setup

setup(
    name="cli-anything-verilator",
    version="1.0.0",
    description="Agent-native stateful CLI harness for Verilator simulation, VCD waveform queries, coverage analysis, and GTKWave session generation",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    include_package_data=True,
    package_data={
        "cli_anything.verilator": ["skills/*.md"],
    },
    install_requires=[
        "click>=8.0",
        "prompt_toolkit>=3.0",
    ],
    entry_points={
        "console_scripts": [
            "cli-anything-verilator=cli_anything.verilator.verilator_cli:main",
        ],
    },
    python_requires=">=3.10",
)

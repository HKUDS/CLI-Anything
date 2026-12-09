from __future__ import annotations

from setuptools import find_namespace_packages, setup


setup(
    name="cli-anything-medical-literature",
    version="0.1.0",
    description="Local, citation-first medical literature search CLI",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    python_requires=">=3.10",
    install_requires=["click>=8.0.0", "defusedxml>=0.7.1"],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-medical-literature=cli_anything.medical_literature.cli:entrypoint",
        ],
    },
    package_data={
        "cli_anything.medical_literature": ["skills/SKILL.md"],
    },
    include_package_data=True,
    zip_safe=False,
)

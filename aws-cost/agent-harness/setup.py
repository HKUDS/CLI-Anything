#!/usr/bin/env python3
"""setup.py for cli-anything-aws-cost. Install: pip install -e ."""

from setuptools import setup, find_namespace_packages

with open("cli_anything/aws_cost/README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-aws-cost",
    version="1.0.0",
    author="cli-anything contributors",
    author_email="",
    description="AWS Cost Explorer spend per service and project tag for agents, cached, capped",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/HKUDS/CLI-Anything",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Topic :: Office/Business :: Financial",
        "License :: OSI Approved :: Apache Software License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0.0",
        "prompt-toolkit>=3.0.0",
        "boto3>=1.28.0",
    ],
    extras_require={"dev": ["pytest>=7.0.0"]},
    entry_points={
        "console_scripts": [
            "cli-anything-aws-cost=cli_anything.aws_cost.aws_cost_cli:main",
        ],
    },
    package_data={"cli_anything.aws_cost": ["skills/*.md"]},
    include_package_data=True,
    zip_safe=False,
)

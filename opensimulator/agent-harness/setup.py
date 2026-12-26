from setuptools import setup, find_namespace_packages

with open("cli_anything/opensimulator/README.md", "r") as fh:
    long_description = fh.read()

setup(
    name="cli-anything-opensimulator",
    version="0.1.0",
    description="Stateful CLI harness for the OpenSimulator REST console",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="cli-anything",
    url="https://github.com/HKUDS/CLI-Anything",
    project_urls={
        "Source": "https://github.com/HKUDS/CLI-Anything",
        "Tracker": "https://github.com/HKUDS/CLI-Anything/issues",
    },
    python_requires=">=3.10",
    install_requires=[
        "click>=8.0",
    ],
    extras_require={
        "dev": [
            "pytest>=7.0",
        ],
    },
    packages=find_namespace_packages(include=["cli_anything.*"]),
    include_package_data=True,
    package_data={
        "cli_anything.opensimulator": ["README.md", "skills/*.md"],
    },
    entry_points={
        "console_scripts": [
            "cli-anything-opensimulator=cli_anything.opensimulator.opensimulator_cli:cli_main",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Environment :: Console",
        "Intended Audience :: System Administrators",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Topic :: System :: Systems Administration",
        "Topic :: Games/Entertainment",
    ],
    keywords="opensimulator opensim virtual world grid console cli",
)

"""FileWatcher package setup."""
from setuptools import setup

setup(
    name="filewatcher",
    version="1.0.0",
    description="Real-time file system event monitor with zero dependencies",
    long_description=open("README.md").read(),
    long_description_content_type="text/markdown",
    author="Logan Smith / Metaphy LLC",
    python_requires=">=3.8",
    py_modules=["filewatcher"],
    entry_points={
        "console_scripts": [
            "filewatcher=filewatcher:main",
        ],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Topic :: System :: Filesystems",
        "Topic :: System :: Monitoring",
    ],
)

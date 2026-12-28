from setuptools import setup, find_packages

setup(
    name="vstego",
    version="0.1.0",
    description="OutGuess-style steganography, generalized to image/video in image/video",
    packages=find_packages(),
    install_requires=["numpy>=1.24", "Pillow>=9.0"],
    python_requires=">=3.10",
    entry_points={
        "console_scripts": [
            "vstego=vstego.cli:main",
        ],
    },
)

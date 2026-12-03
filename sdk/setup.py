from setuptools import setup, Extension, find_packages
import sys

import shutil

try:
    from Cython.Build import cythonize
    has_compiler = bool(shutil.which("gcc") or shutil.which("clang") or shutil.which("cc"))
    USE_CYTHON = has_compiler
except ImportError:
    USE_CYTHON = False

ext_modules = []
if USE_CYTHON:
    ext_modules = cythonize(
        [
            Extension("agentguard_client.client", ["sdk/agentguard_client/client.py"]),
            Extension("agentguard_client.models", ["sdk/agentguard_client/models.py"]),
            Extension("agentguard_client.verifier", ["sdk/agentguard_client/verifier.py"]),
            Extension("agentguard_client.exceptions", ["sdk/agentguard_client/exceptions.py"]),
        ],
        compiler_directives={"language_level": "3"},
    )


setup(
    name="agentguard-client",
    version="1.0.0",
    description="AgentGuard AI Embedded SDK",
    author="AgentGuard Team",
    package_dir={"": "sdk"},
    packages=["agentguard_client"],
    ext_modules=ext_modules,
    install_requires=[
        "httpx>=0.24.0",
        "cryptography>=41.0.0",
    ],
    python_requires=">=3.9",
)

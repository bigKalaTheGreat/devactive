from pathlib import Path

from app.ai.tools.technology_detector.detector import (
    TechnologyDetector,
)


def write_file(
    root: Path,
    relative_path: str,
    content: str,
) -> None:
    path = root / relative_path
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    path.write_text(
        content,
        encoding="utf-8",
    )


def test_react_typescript_nextjs_project(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
  "dependencies": {
    "next": "16.0.0",
    "react": "19.0.0",
    "react-dom": "19.0.0"
  },
  "devDependencies": {
    "typescript": "5.0.0"
  }
}
""",
    )

    write_file(
        tmp_path,
        "tsconfig.json",
        "{}",
    )

    write_file(
        tmp_path,
        "src/App.tsx",
        """
import React from "react";

export default function App() {
    return <div>Hello</div>;
}
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True

    assert "TypeScript" in result["technologies"]["languages"]
    assert "React" in result["technologies"]["frameworks"]
    assert "Next.js" in result["technologies"]["frameworks"]

    assert len(result["projects"]) == 1


def test_javascript_react_project(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
  "dependencies": {
    "react": "19.0.0",
    "react-dom": "19.0.0"
  }
}
""",
    )

    write_file(
        tmp_path,
        "src/App.jsx",
        """
import React from "react";

export default function App() {
    return <div>Hello</div>;
}
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True
    assert "JavaScript" in result["technologies"]["languages"]
    assert "React" in result["technologies"]["frameworks"]
    assert "Next.js" not in result["technologies"]["frameworks"]


def test_vue_typescript_project(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
  "dependencies": {
    "vue": "3.0.0"
  },
  "devDependencies": {
    "typescript": "5.0.0"
  }
}
""",
    )

    write_file(
        tmp_path,
        "tsconfig.json",
        "{}",
    )

    write_file(
        tmp_path,
        "src/App.vue",
        """
<script setup lang="ts">
const message: string = "Hello";
</script>

<template>
  <div>{{ message }}</div>
</template>
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True
    assert "TypeScript" in result["technologies"]["languages"]
    assert "Vue" in result["technologies"]["frameworks"]


def test_fastapi_python_project(tmp_path):
    write_file(
        tmp_path,
        "requirements.txt",
        """
fastapi==0.116.0
sqlalchemy==2.0.0
""",
    )

    write_file(
        tmp_path,
        "app/main.py",
        """
from fastapi import FastAPI
from sqlalchemy import create_engine

app = FastAPI()
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True
    assert "Python" in result["technologies"]["languages"]
    assert "FastAPI" in result["technologies"]["frameworks"]
    assert "SQLAlchemy" in result["technologies"]["libraries"]


def test_go_gin_project(tmp_path):
    write_file(
        tmp_path,
        "go.mod",
        """
module example.com/test

go 1.22

require github.com/gin-gonic/gin v1.9.1
""",
    )

    write_file(
        tmp_path,
        "main.go",
        """
package main

import "github.com/gin-gonic/gin"

func main() {
    gin.Default()
}
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True
    assert "Go" in result["technologies"]["languages"]
    assert "Gin" in result["technologies"]["frameworks"]


def test_multiple_projects_are_detected_independently(tmp_path):
    write_file(
        tmp_path,
        "frontend/package.json",
        """
{
  "dependencies": {
    "react": "19.0.0"
  }
}
""",
    )

    write_file(
        tmp_path,
        "frontend/src/App.jsx",
        """
import React from "react";
""",
    )

    write_file(
        tmp_path,
        "api/go.mod",
        """
module example.com/api

go 1.22

require github.com/gin-gonic/gin v1.9.1
""",
    )

    write_file(
        tmp_path,
        "api/main.go",
        """
package main

import "github.com/gin-gonic/gin"
""",
    )

    result = TechnologyDetector(tmp_path).detect()

    assert result["success"] is True
    assert len(result["projects"]) == 2

    ecosystems = {
        project["ecosystem"]
        for project in result["projects"]
    }

    assert "node" in ecosystems
    assert "go" in ecosystems
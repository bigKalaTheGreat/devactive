from pathlib import Path

from app.ai.tools.dependency_audit.auditor import DependencyAuditor


def write_file(root: Path, relative_path: str, content: str) -> None:
    path = root / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_no_supported_ecosystem(tmp_path):
    write_file(
        tmp_path,
        "README.md",
        "# Test project\n",
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "SKIPPED"
    assert result["success"] is True
    assert result["ecosystems"] == []
    assert result["problems"] == []


def test_mixed_project_all_dependencies_declared(tmp_path):
    # Python
    write_file(
        tmp_path,
        "python-app/requirements.txt",
        "fastapi==0.141.1\n",
    )

    write_file(
        tmp_path,
        "python-app/main.py",
        "from fastapi import FastAPI\n\napp = FastAPI()\n",
    )

    # Node
    write_file(
        tmp_path,
        "frontend/package.json",
        """
{
  "name": "mixed-frontend",
  "version": "1.0.0",
  "dependencies": {
    "react": "19.0.0"
  }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "frontend/index.js",
        """
import React from "react";

export default function App() {
    return React.createElement("div", null, "DevActive");
}
""".strip(),
    )

    # Go
    write_file(
        tmp_path,
        "go-service/go.mod",
        """
module example.com/mixed-go

go 1.22

require github.com/google/uuid v1.6.0
""".strip(),
    )

    write_file(
        tmp_path,
        "go-service/main.go",
        """
package main

import (
    "fmt"
    "github.com/google/uuid"
)

func main() {
    id := uuid.New()
    fmt.Println(id)
}
""".strip(),
    )

    # Rust
    write_file(
        tmp_path,
        "rust-service/Cargo.toml",
        """
[package]
name = "mixed-rust"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = "1.0"
""".strip(),
    )

    write_file(
        tmp_path,
        "rust-service/src/main.rs",
        """
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
struct User {
    name: String,
}

fn main() {
    let user = User {
        name: String::from("DevActive"),
    };

    println!("{}", user.name);
}
""".strip(),
    )

    # JVM / Maven
    write_file(
        tmp_path,
        "java-service/pom.xml",
        """
<project>
    <modelVersion>4.0.0</modelVersion>

    <groupId>com.example</groupId>
    <artifactId>mixed-java</artifactId>
    <version>1.0.0</version>

    <dependencies>
        <dependency>
            <groupId>com.google.guava</groupId>
            <artifactId>guava</artifactId>
            <version>33.0.0</version>
        </dependency>
    </dependencies>
</project>
""".strip(),
    )

    write_file(
        tmp_path,
        "java-service/src/main/java/com/example/Main.java",
        """
package com.example;

import com.google.common.collect.ImmutableList;

public class Main {
    public static void main(String[] args) {
        ImmutableList<String> values =
            ImmutableList.of("DevActive", "audit");

        System.out.println(values);
    }
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == [
        "go",
        "jvm",
        "node",
        "python",
        "rust",
    ]
    assert result["problems"] == []


def test_mixed_project_failure_isolation(tmp_path):
    # Python
    write_file(
        tmp_path,
        "python-app/requirements.txt",
        "fastapi==0.141.1\n",
    )

    write_file(
        tmp_path,
        "python-app/main.py",
        "from fastapi import FastAPI\n",
    )

    # Node
    write_file(
        tmp_path,
        "frontend/package.json",
        """
{
  "name": "mixed-frontend",
  "version": "1.0.0",
  "dependencies": {
    "react": "19.0.0"
  }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "frontend/index.js",
        'import React from "react";\n',
    )

    # Go intentionally missing github.com/google/uuid.
    write_file(
        tmp_path,
        "go-service/go.mod",
        """
module example.com/mixed-go

go 1.22
""".strip(),
    )

    write_file(
        tmp_path,
        "go-service/main.go",
        """
package main

import (
    "fmt"
    "github.com/google/uuid"
)

func main() {
    id := uuid.New()
    fmt.Println(id)
}
""".strip(),
    )

    # Rust
    write_file(
        tmp_path,
        "rust-service/Cargo.toml",
        """
[package]
name = "mixed-rust"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = "1.0"
""".strip(),
    )

    write_file(
        tmp_path,
        "rust-service/src/main.rs",
        """
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
struct User {
    name: String,
}
""".strip(),
    )

    # JVM
    write_file(
        tmp_path,
        "java-service/pom.xml",
        """
<project>
    <modelVersion>4.0.0</modelVersion>

    <groupId>com.example</groupId>
    <artifactId>mixed-java</artifactId>
    <version>1.0.0</version>

    <dependencies>
        <dependency>
            <groupId>com.google.guava</groupId>
            <artifactId>guava</artifactId>
            <version>33.0.0</version>
        </dependency>
    </dependencies>
</project>
""".strip(),
    )

    write_file(
        tmp_path,
        "java-service/src/main/java/com/example/Main.java",
        """
package com.example;

import com.google.common.collect.ImmutableList;

public class Main {
    public static void main(String[] args) {
        ImmutableList<String> values =
            ImmutableList.of("DevActive");

        System.out.println(values);
    }
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False
    assert len(result["problems"]) == 1

    go_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "go"
    )

    assert go_result["status"] == "ISSUES_FOUND"
    assert go_result["success"] is False

    assert any(
        problem["module"] == "github.com/google/uuid"
        for problem in go_result["problems"]
    )

    for ecosystem in [
        "jvm",
        "node",
        "python",
        "rust",
    ]:
        ecosystem_result = next(
            item
            for item in result["results"]
            if item["ecosystem"] == ecosystem
        )

        assert ecosystem_result["status"] == "PASS"
        assert ecosystem_result["success"] is True
        assert ecosystem_result["problems"] == []
def test_go_declared_dependency_passes(tmp_path):
    write_file(
        tmp_path,
        "go.mod",
        """
module example.com/test

go 1.22

require github.com/google/uuid v1.6.0
""".strip(),
    )

    write_file(
        tmp_path,
        "main.go",
        """
package main

import (
    "fmt"
    "github.com/google/uuid"
)

func main() {
    id := uuid.New()
    fmt.Println(id)
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["go"]
    assert result["problems"] == []


def test_go_undeclared_dependency_is_detected(tmp_path):
    write_file(
        tmp_path,
        "go.mod",
        """
module example.com/test

go 1.22
""".strip(),
    )

    write_file(
        tmp_path,
        "main.go",
        """
package main

import (
    "fmt"
    "github.com/google/uuid"
)

func main() {
    id := uuid.New()
    fmt.Println(id)
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False

    assert len(result["problems"]) == 1

    problem = result["problems"][0]

    assert problem["type"] == "undeclared_dependency"
    assert problem["import"] == "github.com/google/uuid"
    assert problem["module"] == "github.com/google/uuid"


def test_go_local_module_is_not_reported_as_external_dependency(
    tmp_path,
):
    write_file(
        tmp_path,
        "go.mod",
        """
module example.com/test

go 1.22
""".strip(),
    )

    write_file(
        tmp_path,
        "main.go",
        """
package main

import (
    "fmt"
    "example.com/test/internal/config"
)

func main() {
    fmt.Println(config.Name())
}
""".strip(),
    )

    write_file(
        tmp_path,
        "internal/config/config.go",
        """
package config

func Name() string {
    return "test"
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True

    go_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "go"
    )

    project = go_result["projects"][0]

    assert "example.com/test/internal/config" in (
        project["source_modules"]
    )

    assert project["external_modules"] == []
    assert project["missing_declarations"] == []
def test_rust_declared_dependency_passes(tmp_path):
    write_file(
        tmp_path,
        "Cargo.toml",
        """
[package]
name = "devactive_test"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = "1.0"
""".strip(),
    )

    write_file(
        tmp_path,
        "src/main.rs",
        """
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
struct User {
    name: String,
}

fn main() {}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["rust"]
    assert result["problems"] == []


def test_rust_undeclared_dependency_is_detected(tmp_path):
    write_file(
        tmp_path,
        "Cargo.toml",
        """
[package]
name = "devactive_test"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = "1.0"
""".strip(),
    )

    write_file(
        tmp_path,
        "src/main.rs",
        """
use serde::Serialize;
use uuid::Uuid;

#[derive(Serialize)]
struct User {
    id: Uuid,
}

fn main() {}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False

    assert len(result["problems"]) == 1

    problem = result["problems"][0]

    assert problem["type"] == "undeclared_dependency"
    assert problem["crate"] == "uuid"
    assert problem["dependency"] == "uuid"


def test_rust_local_module_is_not_reported_as_external_dependency(
    tmp_path,
):
    write_file(
        tmp_path,
        "Cargo.toml",
        """
[package]
name = "devactive_test"
version = "0.1.0"
edition = "2021"
""".strip(),
    )

    write_file(
        tmp_path,
        "src/main.rs",
        """
mod config;

use config::name;

fn main() {
    println!("{}", name());
}
""".strip(),
    )

    write_file(
        tmp_path,
        "src/config.rs",
        """
pub fn name() -> &'static str {
    "test"
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []
def test_node_declared_dependency_passes(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
    "name": "devactive-test",
    "version": "1.0.0",
    "dependencies": {
        "react": "19.0.0"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "src/index.js",
        """
import React from "react";

console.log(React);
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["node"]
    assert result["problems"] == []


def test_node_undeclared_dependency_is_detected(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
    "name": "devactive-test",
    "version": "1.0.0",
    "dependencies": {}
}
""".strip(),
    )

    write_file(
        tmp_path,
        "src/index.js",
        """
import axios from "axios";

console.log(axios);
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False

    assert len(result["problems"]) == 1

    problem = result["problems"][0]

    assert problem["type"] == "undeclared_dependency"
    assert problem["package"] == "axios"


def test_node_local_import_is_not_reported_as_external_dependency(
    tmp_path,
):
    write_file(
        tmp_path,
        "package.json",
        """
{
    "name": "devactive-test",
    "version": "1.0.0",
    "dependencies": {}
}
""".strip(),
    )

    write_file(
        tmp_path,
        "src/index.js",
        """
import { greet } from "./utils/greet.js";

console.log(greet());
""".strip(),
    )

    write_file(
        tmp_path,
        "src/utils/greet.js",
        """
export function greet() {
    return "hello";
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []
def test_node_tsconfig_alias_is_treated_as_local(tmp_path):
    write_file(
        tmp_path,
        "package.json",
        """
{
    "name": "alias-test",
    "version": "1.0.0",
    "dependencies": {}
}
""".strip(),
    )

    write_file(
        tmp_path,
        "tsconfig.json",
        """
{
    "compilerOptions": {
        "baseUrl": ".",
        "paths": {
            "@/*": ["src/*"]
        }
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "src/index.ts",
        """
import { greet } from "@/utils/greet";

console.log(greet());
""".strip(),
    )

    write_file(
        tmp_path,
        "src/utils/greet.ts",
        """
export function greet() {
    return "hello";
}
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []


def test_node_projects_are_audited_independently(
    tmp_path,
):
    write_file(
        tmp_path,
        "frontend/package.json",
        """
{
    "name": "frontend",
    "version": "1.0.0",
    "dependencies": {
        "react": "19.0.0"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "frontend/src/index.js",
        """
import React from "react";
""".strip(),
    )

    write_file(
        tmp_path,
        "admin/package.json",
        """
{
    "name": "admin",
    "version": "1.0.0",
    "dependencies": {
        "axios": "1.0.0"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "admin/src/index.js",
        """
import axios from "axios";
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["node"]

    node_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "node"
    )

    assert len(node_result["projects"]) == 2

    project_roots = {
        project["project_root"]
        for project in node_result["projects"]
    }

    assert str(tmp_path / "frontend") in project_roots
    assert str(tmp_path / "admin") in project_roots
def test_dotnet_declared_dependency_passes(tmp_path):
    write_file(
        tmp_path,
        "Api/Api.csproj",
        """
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Newtonsoft.Json" Version="13.0.3" />
  </ItemGroup>
</Project>
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/Program.cs",
        """
using Newtonsoft.Json;

var json = JsonConvert.SerializeObject(new { name = "DevActive" });
Console.WriteLine(json);
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []


def test_dotnet_undeclared_dependency_is_detected(tmp_path):
    write_file(
        tmp_path,
        "Api/Api.csproj",
        """
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/Program.cs",
        """
using Newtonsoft.Json;

var json = JsonConvert.SerializeObject(new { name = "DevActive" });
Console.WriteLine(json);
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False

    dotnet_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "dotnet"
    )

    assert any(
        problem["type"] == "undeclared_dependency"
        and problem["namespace"] == "Newtonsoft.Json"
        for problem in dotnet_result["problems"]
    )


def test_dotnet_local_namespace_is_not_reported_as_external(
    tmp_path,
):
    write_file(
        tmp_path,
        "Api/Api.csproj",
        """
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/Services/UserService.cs",
        """
namespace Api.Services;

public class UserService
{
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/Program.cs",
        """
using Api.Services;

var service = new UserService();
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []


def test_dotnet_projects_are_audited_independently(
    tmp_path,
):
    write_file(
        tmp_path,
        "Api/Api.csproj",
        """
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Newtonsoft.Json" Version="13.0.3" />
  </ItemGroup>
</Project>
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/Program.cs",
        """
using Newtonsoft.Json;

var json = JsonConvert.SerializeObject(new { name = "API" });
""".strip(),
    )

    write_file(
        tmp_path,
        "Worker/Worker.csproj",
        """
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Serilog" Version="4.0.0" />
  </ItemGroup>
</Project>
""".strip(),
    )

    write_file(
        tmp_path,
        "Worker/Program.cs",
        """
using Serilog;

Log.Logger = new LoggerConfiguration().CreateLogger();
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["dotnet"]

    dotnet_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "dotnet"
    )

    assert len(dotnet_result["projects"]) == 2

    project_roots = {
        project["project_root"]
        for project in dotnet_result["projects"]
    }

    assert str(tmp_path / "Api") in project_roots
    assert str(tmp_path / "Worker") in project_roots
def test_php_declared_dependency_passes(tmp_path):
    write_file(
        tmp_path,
        "Api/composer.json",
        """
{
    "name": "devactive/api",
    "require": {
        "guzzlehttp/guzzle": "^7.9"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/src/Client.php",
        """
<?php

use GuzzleHttp\\Client;

$client = new Client();
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []


def test_php_undeclared_dependency_is_detected(tmp_path):
    write_file(
        tmp_path,
        "Api/composer.json",
        """
{
    "name": "devactive/api",
    "require": {}
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/src/Client.php",
        """
<?php

use GuzzleHttp\\Client;

$client = new Client();
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "ISSUES_FOUND"
    assert result["success"] is False

    php_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "php"
    )

    assert any(
        problem["type"] == "undeclared_dependency"
        and problem["namespace"] == "GuzzleHttp\\Client"
        for problem in php_result["problems"]
    )


def test_php_local_namespace_is_not_reported_as_external(
    tmp_path,
):
    write_file(
        tmp_path,
        "Api/composer.json",
        """
{
    "name": "devactive/api",
    "autoload": {
        "psr-4": {
            "App\\\\": "src/"
        }
    },
    "require": {}
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/src/Services/UserService.php",
        """
<?php

namespace App\\Services;

class UserService
{
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/src/index.php",
        """
<?php

use App\\Services\\UserService;

$service = new UserService();
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["problems"] == []


def test_php_projects_are_audited_independently(
    tmp_path,
):
    write_file(
        tmp_path,
        "Api/composer.json",
        """
{
    "name": "devactive/api",
    "require": {
        "guzzlehttp/guzzle": "^7.9"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Api/src/Client.php",
        """
<?php

use GuzzleHttp\\Client;

$client = new Client();
""".strip(),
    )

    write_file(
        tmp_path,
        "Admin/composer.json",
        """
{
    "name": "devactive/admin",
    "require": {
        "monolog/monolog": "^3.0"
    }
}
""".strip(),
    )

    write_file(
        tmp_path,
        "Admin/src/Logger.php",
        """
<?php

use Monolog\\Logger;

$logger = new Logger("admin");
""".strip(),
    )

    result = DependencyAuditor(tmp_path).audit()

    assert result["status"] == "PASS"
    assert result["success"] is True
    assert result["ecosystems"] == ["php"]

    php_result = next(
        item
        for item in result["results"]
        if item["ecosystem"] == "php"
    )

    assert len(php_result["projects"]) == 2

    project_roots = {
        project["project_root"]
        for project in php_result["projects"]
    }

    assert str(tmp_path / "Api") in project_roots
    assert str(tmp_path / "Admin") in project_roots

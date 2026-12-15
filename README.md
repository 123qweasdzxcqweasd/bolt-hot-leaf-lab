# BOLT 热叶函数对齐实验

本仓库记录 AI 参与设计与实现的研究原型。
原设计文档记录制作机结果。

## 1. 实验环境

- CPU：Intel Core i5-12500H
- 内存：16GB
- 操作系统：Windows + WSL2
- Linux 发行版：Ubuntu 24.04 LTS
- Docker Engine：29.10.2
- CPU 架构：x86_64

## 2. 实验结果

新机实验数据保存在 evidence 目录中。

- 实验状态：experiments-completed
- 测试范围：all
- 正式测试轮数：15
- 预热次数：2
- 优化涉及函数数量：556（leaf560）

在本机 leaf560-eval 测试中，开启优化后相对于上游
BOLT 的配对加速比约为 0.913 倍，折算耗时约增加 9.5%。

该测试负载出现性能回退，其他测试结果详见 evidence 目录。

## 3. 仓库结构

- source：实验源码及测试负载
- patches：LLVM BOLT 优化补丁
- evidence：本机实验结果及验证数据
- 设计文档.pdf：实验设计与验证说明
- 设计文档.html：网页版设计文档
- run-experiment.sh：Linux 实验启动脚本
- run-experiment.ps1：Windows 实验启动脚本
- RUN-REPRODUCE.cmd：Windows 一键复现脚本
- setup_docker_ubuntu.sh：Docker 环境安装脚本
- README-FIRST.txt：完整复现说明
- SHA256SUMS：镜像完整性校验文件
- release-manifest.json：原始发布信息

## 4. 实验复现

请从 GitHub Releases 下载包含 Docker 镜像的完整 ZIP，
解压后按照 README-FIRST.txt 中的步骤复现实验。

## 5. 项目维护者

- Name：imzyy
- GitHub：https://github.com/123qweasdzxcqweasd

BOLT 热叶函数组紧凑对齐：运行说明

本包包含新增优化的研究实现、代码 patch、预编译 Docker 镜像、负载、真实实验结果和设计文档。方案与实现有 AI 参与；课件要求不能直接采用 AI 生成的优化方案，因此本包不能作为“本人独立原创”的证明。请先阅读设计文档的来源和局限声明，再按课程规则决定如何研究、修改和使用。

你的电脑：i5-12500H，64 位，12 核/16 线程，约 15.7GiB 内存，D 盘约 88.1GiB 可用，适合运行本包。另一台电脑尚未由本助手实际操作；第一次执行仍会进行环境和正确性检查。
镜像使用 Linux amd64；不依赖 GPU。运行阶段不用下载 LLVM、不编译 C++，也不需要 perf/LBR 权限。镜像中的数据、两份 BOLT 和脚本已预置，容器使用 --network none。

一、首次准备 WSL / Docker（只做一次，已有可用环境时跳过）

1. 在 Windows PowerShell 检查：
   wsl --version
   wsl --list --verbose
   需要 WSL2。若版本较旧或不支持 --location，可先执行 wsl --update，按系统提示处理；不要重装或删除已有发行版。

2. 若尚未安装 Ubuntu，建议放在 D 盘。在 PowerShell 执行：
   wsl --set-default-version 2
   wsl --install -d Ubuntu-24.04 --location D:\WSL\BOLT --web-download
   首次打开 Ubuntu 时，按提示创建 Linux 用户与密码。若 Windows 要求启用功能或重启，由你按提示操作。
   已有 Ubuntu 时，直接使用已有发行版；不要重复安装或覆盖它。

3. 解压 ZIP，把其中的 BOLT-full 文件夹放到 D:\，确认存在 D:\BOLT-full\RUN-REPRODUCE.cmd。在 Ubuntu 终端执行：
   sudo bash /mnt/d/BOLT-full/setup_docker_ubuntu.sh
   这是首次安装 Docker 的环境配置，需要联网。脚本仅面向 Ubuntu 24.04；已有 Docker 时保留其安装。
   安装成功后可执行 sudo docker info，预期 Server 为 Linux、架构 x86_64 / amd64。
   若使用 Docker Desktop，启动其 WSL2 后端即可，不必再安装第二套 Docker Engine。

Ubuntu 的 WSL 数据磁盘位于 D 盘时，发行版内的 /var/lib/docker 和 /var/lib/containerd 也位于该磁盘中。仅把压缩包放到 D 盘不会移动已有 Docker 数据磁盘。
本包实际大小见 release-manifest.json。C 盘仍需给 Windows、临时文件和 WSL 系统开销留余量，但不需要为本实验在另一台电脑保存 LLVM 编译缓存，也无需先调整分区。

二、一键运行

方式 A：Windows 双击 RUN-REPRODUCE.cmd。
它优先使用 Windows Docker CLI；若没有，则自动选择 Ubuntu-24.04 或唯一的 WSL 发行版。Docker 服务需已启动。

方式 B：在 Ubuntu 终端执行一条命令：
   sudo bash /mnt/d/BOLT-full/run-experiment.sh

方式 C：在解压目录打开 PowerShell，显式指定发行版：
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run-experiment.ps1 -WslDistribution Ubuntu-24.04 -WslUser root
将 Ubuntu-24.04 替换为 wsl --list --verbose 中的实际名称。

首次运行自动校验 SHA256、导入镜像；同一 Docker 实例中再次使用同一镜像时复用导入记录。不同存储后端可能显示不同镜像 ID，因此不强制与生产电脑的 ID 相同。
默认运行全部负载：2 轮预热、15 轮正式测量、同轮随机交替执行各版本。首次导入和完整实验需要一定时间。结果在全部计时完成后才从 Linux 文件系统导出到 Windows。

快速检查（不替代默认完整测量）：
   sudo bash /mnt/d/BOLT-full/run-experiment.sh --suite leaf --rounds 5 --warmups 1
PowerShell 对应参数：-Suite leaf -Rounds 5 -Warmups 1。

三、五组对照与结果

original：原始程序。
baseline：固定最新主线提交的上游 BOLT。
patched-off：相同主线加 patch，新增开关关闭。
patched-on：相同修改版，开启 --pack-hot-leaf-functions。
global-align16：上游 BOLT 对所有函数设置 16 字节对齐的消融对照。
所有优化版本使用同一份真实插桩 profile；训练与计时使用不同参数。

每次结果写入 results\bolt-experiment-时间-进程号\ 下的时间戳目录：
  REPRODUCE_OK         所有所选流程、正确性、布局和保护条件检查通过后生成
  run-status.json      成功为 experiments-completed；记录源码、patch 和工具哈希
  results.csv         逐用例统计与 95% bootstrap 区间
  result-table.log    文本统计表
  leaf / stream / zstd 真实 profile、输出 ELF、日志与原始逐轮样本
  */*/policy.json     新策略是否触发、保护条件是否保持装载镜像一致
  */*/elf-metrics.json 叶函数跨度与装载节/段信息
  guards              缺少 profile、自定义对齐等保护条件的检查

speedup 相对 baseline，按逐轮时间比值的中位数计算，可能与两列时间中位数直接相除不同。>1 表示本次测量更快；95% 区间跨 1 时，不能认定有确定的性能变化。
REPRODUCE_OK 表示实验和检查成功，不表示每种 CPU、每项负载都必然加速。失败时保留日志，不能把该次当作有效实验结果。
若数据导出失败，启动器保留容器并打印其名称，供恢复结果。

四、你的 i5-12500H 与生产电脑的差异

镜像固定软件、应用二进制、数据和脚本；宿主 CPU、WSL 内核、功耗和后台负载仍会影响时间。不能跨电脑混用 original 与 patched-on 的时间计算加速比。
i5-12500H 的混合核心调度可能增加测量波动。容器默认绑定允许的第一个逻辑 CPU；这不保证 WSL 虚拟 CPU 始终对应同一类物理核心。建议接通电源，关闭大型后台任务，并保留 environment.json。必要时可使用 --cpu 指定允许的逻辑 CPU（PowerShell 为 -Cpu），但仍应记录 WSL 调度限制。
默认 32KiB 工作集阈值是优化策略的模型预算，不是检测到的硬件缓存容量。不保证不同处理器上有相同收益。设计文档记录本机证据、未验证范围和适用局限。

五、查看和修改源码（正常运行不需要这些步骤）

patches\hot-leaf-packing.patch 为核心代码 patch，base 提交和 SHA256 见 patch-info.json。
source\Dockerfile 为从头构建配方；文档给出源码应用及构建命令。构建需要联网和较大的时间/空间，不建议在另一台电脑重新构建来完成首次复现。
上游和修改版回归日志、构建工具版本、源码查重记录均随包提供。没有通过的结果不会替换为模拟数据。

官方参考：
https://learn.microsoft.com/en-us/windows/wsl/basic-commands
https://docs.docker.com/engine/install/ubuntu/
https://docs.docker.com/build/building/multi-platform/

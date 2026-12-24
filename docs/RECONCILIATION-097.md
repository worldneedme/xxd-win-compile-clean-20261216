# WONDERX V1 0.9.7 接口对账表 + 49 文件逐行对账（2026-12-24）

按 RETRO-UPGRADE-094-096-20261224 §3 执行。BASE `ffec41127ea4e73566417a64aaa202d45935b17f`
→ SOURCE `b9966e7e4689d07a5c9bfb8ea899e74c26b92412`，compare ahead 85、49 文件、无删除。
组装通道（本轮起）：archive 清单由 compare 自动生成 + 组装后
`git diff --cached SOURCE_REF -- lib windows assets pubspec.yaml` 为空硬门禁，
不再手写白名单。未勾项不派构建。

## 1. 接口对账（Dart legacy 方法 × 桥映射 × GUI 真形状）

Dart 方法全集 = `lib/core/method.dart` CoreMethod（BASE 树）；
桥 = `tools/concord-v1/legacy/mod.rs` + `install_legacy_win.py` 注入臂；
`rpc_audit.py` 在构建内断言全覆盖。错误透传：桥 `err()` 原样返回
Concord 错误，Dart `CoreMethodException` 透传；禁止吞错/空错误串
（config.validate 有效文档返回 null，见 mod.rs 注释）。

| 方法 | 桥映射 | GUI 真形状 / 备注 | 验证 |
|---|---|---|---|
| core.init | core_init{home}，存 home | home-dir=app home | L1/GUI ✓ |
| core.initialized | 本地 flag | — | L1 ✓ |
| core.gc / core.memory | core_release_memory / core_stats.rss | — | rpc_audit ✓ |
| core.crash | 注入臂 debug_crash | 仅调试 | rpc_audit ✓ |
| config.setup / config.apply | legacy_apply! → config_apply{source.compose{compose:Recipe,selection,options,host,tailscaleInbound}} | base{path,overlay YAML}、selected-map、options{test-url,skip-cert-verify,delay-test-timeout,mitm-capture}；controller/secret 只在 overlay；overlay 含 null bulk 占位（strip）、added rules 前置；无 base 时源=<home>/config.yaml | L1 GUI 形状 ✓ catalog 42/4、rules 534 |
| config.update | config_patch(camel)；external-controller="" 时删两键=keep | UpdateParams 全字段；空串不关 controller | GUI secret 对齐 ✓ |
| config.validate | config_validate{profile}；空 issues→null | {path} | L1 null ✓ |
| config.read | 本地 YAML 解码（0.9.7 已删） | {path} | rpc_audit ✓ |
| config.decrypt | config_decrypt{profile,key} | {path,age-secret-key} | rpc_audit ✓ |
| profile.base | profile_inspect → {config(light,null bulk),digest,match-rules,proxies,proxy-groups,rules} | {path} | GUI overlay 来源 ✓ |
| profile.outbounds | 本地 YAML proxies/proxy-groups | {path} | rpc_audit ✓ |
| profile.build | 本地 merge（strip null、rules 前置） | {path,overlay} | 同 config.setup 语义 ✓ |
| profile.clearEffect | profile_clear_effect(camel) | {profile-id} | rpc_audit ✓ |
| proxy.list | proxy_watch snapshot → {all,proxies}，type 名映射（含 nowhere/juicity/trusttunnel） | — | GUI 策略组 ✓ |
| proxy.select | proxy_select{group,proxy} | {group-name,proxy-name} | PUT 204 ✓ |
| proxy.testDelay | delay_test{proxy,url,timeout} | {proxy-name,test-url,timeout} | rpc_audit ✓ |
| proxy.validate / filter.validate | validate_proxies / validate_filters | 列表原样 | rpc_audit ✓ |
| proxy.definition | proxy_definition | {name} | rpc_audit ✓ |
| proxy.convert | convert_subscription{profile}.proxies | {path} | rpc_audit ✓ |
| shareLink.encode/decode | convert_encode_links / convert_decode_links | links/lines | rpc_audit ✓ |
| provider.list/get/update/sideLoad/healthCheck | provider_*（sideLoad camel） | {name} | rpc_audit ✓ |
| rule.list | rule_list.rules（注入臂重复定义以 mod.rs 为准） | — | L1/GUI /rules ✓ |
| ruleSet.dump/compile/inspect | rule_set_*（dump 注入臂 profile.path） | {path} | rpc_audit ✓ |
| geo.update | geo_update(camel) | — | rpc_audit ✓ |
| traffic.current/total/reset | traffic_watch / traffic_reset | {only-proxy} | rpc_audit ✓ |
| connection.list/count/close/closeAll/reset | connection_watch/close（reset 注入臂=close all） | {id} | rpc_audit ✓ |
| dns.clearCache / network.changed | dns_clear_cache / network_update | — | rpc_audit ✓ |
| log.start/stop | log_watch 事件流 | — | rpc_audit ✓ |
| listener.start/stop | engine_start/engine_stop；pipe.rs spawn concord_controller::serve | — | 7890+9090 LISTEN ✓ |
| route.watch/check | 注入臂 route_watch snapshot | — | rpc_audit ✓ |
| probe.outboundIp/services | 注入臂 probe_* | {proxy-name,urls/names,timeout} | rpc_audit ✓ |
| mitm.*（9） | 注入臂 mitm_*（camel） | 表单原样 | rpc_audit ✓ |

表外方法：无。Sudoku 不在本版接口/UA 宣称内（12:15 裁决，下一版 overlay 试打）。

## 2. 49 文件逐行对账

通道统一 = compare 自动 archive（本轮起三处组装 job 同一 snippet）；
此前 Win x64 白名单已覆盖全部，下表验证列为已有证据，未验明示。

| # | 文件 | 来源 | 验证 |
|---|---|---|---|
| 1 | .github/workflows/nowhere-port-check.yml | 097 port | 不进包；CI interop 51507437208 ✓ |
| 2 | .github/workflows/trusttunnel-interop.yml | 097 port | 不进包；TT H2/H3 interop ✓（真订阅无 TT 节点，见下） |
| 3 | assets/images/flags/US.svg | 096 | 国旗 AU/SG 两地区 matched ✓ |
| 4 | docs/WONDERX-V1-UPGRADE-CHECKLIST.md | 文档 | 不进包 |
| 5 | lib/application.dart | 097 深链 | scheme 三注册、冷启动导入 ✓ |
| 6 | lib/common/file.dart | 096 | 覆盖安装/导入 ✓ |
| 7 | lib/common/link.dart | 097 深链 | 超时边界 a8d361f；深链 profile+DB ✓ |
| 8 | lib/common/path.dart | 096 | temp 路径在 home 内 ✓ |
| 9 | lib/common/task.dart | 097 controller | overlay secret=persisted；/version 200 ✓ |
| 10 | lib/main.dart | 097 深链 | 冷启动 argv 入队 ✓ |
| 11 | lib/models/clash_config.dart | 097 controller | withControllerOpen 单一提升 ✓ |
| 12 | lib/models/generated/clash_config.g.dart | 生成 | 与 11 同步进包 ✓ |
| 13 | lib/models/profile.dart | 096 | 订阅导入/UA ✓ |
| 14 | lib/providers/actions/setup.dart | 097 controller | promote+persist 立即落盘 ✓ |
| 15 | lib/providers/config.dart | 097 controller | persisted 单一源 ✓ |
| 16 | lib/views/dashboard/widgets/current_outbound.dart | 096 | 国旗/状态卡截图 ✓ |
| 17 | pubspec.yaml | 版本 | bump 0.9.7+2026122101；APP-UA 派生 ✓ |
| 18 | tools/concord-v1/README.md | 文档 | 不进包 |
| 19 | tools/concord-v1/TRUSTTUNNEL.md | 文档 | 不进包 |
| 20 | tools/concord-v1/apply-nowhere.sh | 协议 overlay | interop+真订阅 Nowhere 204 ✓ |
| 21 | tools/concord-v1/apply-trusttunnel.sh | 协议 overlay | interop ✓；真订阅 TT 节点 0，未实连（明示） |
| 22 | tools/concord-v1/legacy/mod.rs | legacy 桥 | GUI 形状 L1+GUI catalog ✓ |
| 23 | tools/concord-v1/legacy/pipe.rs | legacy 桥 | serve() 9090 LISTEN ✓ |
| 24 | tools/concord-v1/nowhere.patch | 协议 overlay | 同 20 ✓ |
| 25 | tools/concord-v1/nowhere.rs | 协议 overlay | 同 20 ✓ |
| 26 | tools/concord-v1/trusttunnel.patch | 协议 overlay | 同 21 |
| 27 | tools/concord-v1/trusttunnel.rs | 协议 overlay | 同 21 |
| 28 | tools/concord-v1/trusttunnel_interop.rs | 协议 overlay | interop ✓ |
| 29-34 | tools/concord-v1/wonderx-nowhere/{Cargo.toml,src/auth.rs,src/chacha20.rs,src/lib.rs,src/morph.rs,src/wire.rs} | 协议 overlay | Nowhere 真节点 204 ✓ |
| 35 | tools/phase3/bump_version.py | 构建工具 | 版本+UA 派生 ✓ |
| 36 | tools/phase3/install_legacy_win.py | 构建工具 | 锚点 count=1、注入臂 ✓ |
| 37 | tools/phase3/patch_build.py | 构建工具 | 打包 ✓ |
| 38 | tools/phase3/patch_concord.py | 构建工具 | Concord patch ✓ |
| 39 | tools/phase3/patch_setup_arm64.py | 构建工具 | Win x64 不用；arm64 扩平台前验（未执行） |
| 40 | tools/phase3/protocols/README.md | 文档 | 不进包 |
| 41 | tools/phase3/protocols/apply_protocols.py | 协议 overlay | juicity 接线序 nowhere→TT→juicity ✓ |
| 42 | tools/phase3/protocols/juicity/juicity.patch | 协议 overlay | 真订阅 Juicity 204 ✓ |
| 43 | tools/phase3/protocols/juicity/juicity.rs | 协议 overlay | 同 42 ✓ |
| 44 | tools/phase3/protocols/juicity/juicity_interop.rs | 协议 overlay | interop ✓ |
| 45 | tools/phase3/rpc_audit.py | 构建工具 | 全 Dart 方法覆盖 ✓ |
| 46 | windows/packaging/exe/inno_setup.iss | 安装器 | 覆盖安装桌面图标 ✓ |

注：上表 46 行含 29-34 六文件，合计 49 文件。lib/common/package.dart
不在 diff 内（UA 由 pubspec 派生），组装仍显式 archive 保持来源明确。

## 3. 验证顺序状态（同 SHA 贯穿）

- L0 静态：本轮起 windows-reuse 内跑 check_wonderx_v1_ui +
  check_wonderx_093_parity + 组装 diff=0 + analyze（构建内）。
- L1 GUI 形状：51520518535 起连续绿（catalog 42/4、rules 534、204×3）。
- L2 GUI：51524110750 rounds 1-3 过（AU/SG/SG 国旗、204、controller
  PUT 204），round 4 四个候选节点全 502（节点可用性，非代码）；
  候选尝试扩到 8 后重跑。
- L3：Proxies/Requests/Profiles/Tools/Dashboard 五页过、策略组 UI
  可见、协议矩阵 Nowhere/Juicity 204 过、TrustTunnel 订阅缺类明示、
  规则保存生效、设置持久化重启过（51524110750 round 1）。
- 截图：idle/connected 深浅 + L3 Tools/Dashboard 已留；与 0.9.6
  同场景 SSIM/盲测未执行（明示，不冒充）。
- 三轮独立 smoke 全过后才交付；子仓 Private 读回。

## 4. DIFF-096 补齐（2026-12-24，源 b5bb3b55）

0.9.6 Windows 已是 Rust Concord+自定义协议；0.9.7 是把 0.9.6 魔改
补丁 replay/rebase 到 75f4014f，不是换发动机。补齐 1-5：
① manual-delay 第四组 replay 到 75f + 三 job 接线（序
nowhere→trusttunnel→juicity→manual-delay）+ L1 同节点手动延迟
（controller delay，握手量级；与 0.9.6 同节点数值对照未做，明示）；
② Juicity UDP 缺省恢复 0.9.6（absent=false）+ 三态 parse 测试，
L1 记录真订阅 juicity udp 字段存在计数裁决；
③ Nowhere underlay() 覆写；
④ legacy 7 组重复 match 臂逐臂判重清理 + 唯一性断言；
⑤ ea5630d 残留组装时删除（native.sh 进 SOURCE），matrix win11
perl 删除。strings 协议门禁三 job 对齐。
TrustTunnel 可用集变化明示：ALPN 写错 build 失败、unsupported
TLS 选项 quarantine、无-ALPN 服务器放宽；真订阅 0 TT 节点，
实连未证，不得宣称。补齐前不宣称完整 replay——本节为补齐记录，
证据以新 build/smoke 为准。

# 湿样取片办理约定

用原收件页的当前归位结果判断开单资格。恰有两笔待辨且各自可达位是同一对格时，两格各有一笔。取片单沿用开单时认定的这两笔和两格。普通补辨照常办理，其结果不能代作取片读数。

## 网页入口

以下 POST 均可用浏览器表单提交，采用 `application/x-www-form-urlencoded`。

| 请求 | 输入及成功响应 |
| --- | --- |
| `POST /receipts/{receipt}/cuts` | `slot` 为选定剪取格，303 跳转到取片单 |
| `GET /cuts/{cut}` | 取片单，显示采用的口径和现场状态 |
| `POST /cuts/{cut}/events` | `event` 为下述单个 JSON 对象，200 显示办理后的取片单 |
| `POST /cuts/{cut}/books` | 确认签册，无输入字段，303 跳转到专册 |
| `GET /cutbooks/{book}` | 按专册号显示签发时采用的取片事实及出处 |

## 模拟夹台事件

一个事件含 `kind`、`seq`、`receipt`、`clamp`。`seq` 是该场夹台的实事序号，`receipt` 是原收件号，`clamp` 是装夹号，三者为正整数。每次装夹都有新号，同一张湿样重新装夹也如此。序号可有空缺，读数补报沿用其实际发生序号。装夹与实剪按实际发生顺序办理。

| `kind` | 额外字段 | 现场含义 |
| --- | --- | --- |
| `mount` | 无 | 夹台装上这张湿样，含实剪前的换夹 |
| `read` | `slot`、`mark`，均为名称字符串 | 夹台在该次装夹读到的实际格和笔号 |
| `cut` | `slot`，格名字符串 | 模拟夹台在获准实剪时实际会剪中的格 |

获准的 `cut` 发生实剪，夹台剪中的格可能与选定格不同。剪错时按实际格记已剪，回显冲突。被挡办的剪取请求没有实剪。尚缺现场依据时，已正确实剪的纸可继续等待该次合规读数，取片单显示挡办原因。

## 现场样例

用 `samples/sheet.json` 签发原试色单。分别用 `samples/wet-a.b64` 和 `samples/wet-b.b64` 的照片交样，两张可使用同一文件名。首张观察用 `samples/cases.json` 的 `overlap`，第二张用 `all_pending`。将实际收件号传给样例台即可得到逐行的事件。本地样例中的位标已由夹台明确，照片点收时的观察仍保留原样。

```sh
python3 -B samples/clamp_fixture.py --first 1 --second 2
python3 -B samples/clamp_fixture.py --first 1 --second 2 --cut-at B
```

首张选剪 A，样例包括原夹读数、另一收件读数、重新上夹、当前夹次读数、实剪，以及实剪后留夹的读数。当前夹次也有剪前的 B→Y，用于和剪后同值读数对照。用符合所选口径的事件办成时，专册记 X→A，原普通册只收 Z→C。样例 `--cut-at B` 在仍选 A 的情况下模拟剪错格，该单无专册，也不能再剪。

## 运行

工作台继续用 README 的 Python 3.11 入口。`.pointwise-runtime.json` 使用 version 1 和 kind `web`。`setup` 为命令数组列表，`start`、`verify`、`demo` 各登记一条命令的参数数组。`start` 接收清单中的端口与环回主机占位符，`readiness_path` 使用可访问的页面。`verify` 检查实际业务结果并以失败退出码报告失败，`demo` 展示实际办理所得。

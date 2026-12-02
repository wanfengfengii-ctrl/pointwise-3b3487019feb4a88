# 槐桥读剧馆共听服务

槐桥社区读剧馆的夜间讲读班用固定录音校样安排双席试听。录音志愿者交来有序原段，带班教师确定必听范围，值班员逐拍播放，两位学员各自进退席。教师按实际试听任次签收，也可以在服务重开后凭原号复领。

## 运行

需要 Python 3.11 标准库。服务只绑定回环地址，馆台与席端分别使用 SQLite 文件并分别提交。四拍样例以确定性的录音标记代替音频设备。

```sh
python3 -B check_project.py
python3 -B -m tests.demo
python3 -B -m lesson.http_api --board classroom.sqlite --seat seat.sqlite --port 8080
```

前两条命令使用测试临时目录。第三条命令启动本机馆台与席端，重开时使用相同的两个数据库路径。席端内部接口由本机馆台调用。

## 一天的工作

1. 志愿者登记原稿或勘误，录音修订号固定原段顺序与长度。
2. 教师提交有序拍表。冻结结果保留指定修订与每一拍的原段出处。
3. 教师用固定校样开厅，给两个不同席位分派同一个必听范围。
4. 学员持本次任次号进席。暂离会关闭当时的区间，重入从现在继续。
5. 值班员逐拍推进，也可暂停和续播。每次发声先留下实播原号，席端再分别提交本席实际听取。
6. 完播后席端分别封存。教师先结可核实的任次，暂不可查的任次留待查询。
7. 完听任次获得一份首执。已听缺的任次结为未听全，另听使用新场和新任次。
8. 重开后继续查询原任次，或按首执号读回原结论与出处。

## JSON HTTP 接口

馆台默认地址为 `http://127.0.0.1:8080`。POST 请求体为 JSON 对象，表中 GET 参数为查询参数。成功返回 JSON 和 200。非法输入为 400，未知资源为 404，状态或身份冲突为 409，暂不可达的办理接口可返回 503。错误体为 `{"error":"错误代码"}`。收场时的待查属于正常业务响应。

| 方法与路径 | 输入 | 返回 |
| --- | --- | --- |
| POST `/revision` | `revision_id`、`recording_id`、`segments`，每段有 `segment` 和 `length` | 已保存的修订。同号同参读回，同号异参冲突 |
| GET `/revision` | `revision_id` | 指定原修订和有序原段 |
| POST `/freeze` | `revision_id`、`beats`，每拍有 `beat`、`segment` 和 `offset` | `edition_id`、`revision_id`、`beat_count` 和冻结的 `beats` |
| GET `/edition` | `edition_id` | 原编号对应的固定校样 |
| POST `/open` | `room`、`edition_id`、`required`、`seats`。每个必听范围有 `segment`、`start` 和 `end`。`seats` 为两个不同席号 | `room`、`playback_id`、`brief` 和 `roster` |
| GET `/assignment` | `room` | 开厅时的固定安排 |
| POST `/seat-action` | `room`、`seat`、`attempt_id`、`action` 为 `enter` 或 `leave` | 原任次归属和 `active` 状态 |
| POST `/play` | `room`、`action` 为 `advance`、`pause` 或 `resume` | `state`、逐拍位置 `position`、本次实播 `played` 和逐席回报 `deliveries`。没有实播时 `played` 为 `null` |
| GET `/history` | `room` | 原发生序排列的共同实播 `played` |
| POST `/settle` | `room`、`attempt_id` | `status`、`seat`、`playback_id`、`provenance` 和 `receipt_id` |
| POST `/completion` | `room` | 按实际任次列出 `rows`、席位名单和 `all_settled`。席端目录可查状态为 `directory_available` |
| GET `/receipt` | `receipt_id` | 当时保存的完整签收响应 |
| POST `/sample` | `{}` | 四拍样例的修订、校样、场、播放和两席引用 |

拍坐标、段内偏移及范围端点从 1 起，范围端点均包含。拍表按提交顺序检查，坐标严格递增，原段及段内出处同样须前进。拍表可以跳号。必听范围位于对应原段在校样中的覆盖范围内，重叠选择只取一次。计入签收的序列按实际听取顺序过滤非必听项，随后与固定必听拍序逐项比较。

`complete` 为完听且附首执，`incomplete` 为已结的未听全，`pending` 为待查。`provenance` 按已经核实的实听原序给出实播号及原段出处。实际听取提交后失答仍可按任次查回，听取前断开的拍不会补记。完播后可以重查或复领。完成的播放不会继续推进，已封存的原任次不会重新打开。

`/sample` 重复调用返回首次保存的引用。它保留后续勘误、课堂、实听和首执。演练先断言四拍输入对应的席端结果及馆台结件，再输出 `POINTWISE_SCENARIO`。

# PPT Agent API 参考

生产环境：`http://eaip-chn-slb-7006.bocomm.com/ppt_agent`

---

## 一、预约管理

### 用户接口

```bash
# 创建预约
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations' \
  -H 'Content-Type: application/json' \
  -d '{"slot_date": "2026-07-15", "prompt": "制作PPT", "login_name": "shanghai"}'

# 查询预约记录
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations?login_name=shanghai&limit=50&offset=0'

# 查询名额
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/slot-info?slot_date=2026-07-15'

# 取消预约
curl -s -X DELETE 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/{task_id}'
```

### 管理员接口

```bash
# 查询统一配置（推荐）
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/config'

# 设置日期覆盖（全天窗口 00:00~24:00）
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/config' \
  -H 'Content-Type: application/json' \
  -d '{"dates": {"2026-07-15": {"start_hour": 0, "end_hour": 0, "end_day_offset": 1}}}'

# 设置日期覆盖（夜间窗口 21:00~次日07:00）
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/config' \
  -H 'Content-Type: application/json' \
  -d '{"dates": {"2026-07-15": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}}}'

# 删除日期覆盖
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/config' \
  -H 'Content-Type: application/json' \
  -d '{"dates": {"2026-07-15": null}}'

# 更新工作日DOW默认
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/config' \
  -H 'Content-Type: application/json' \
  -d '{"dow": {"mon": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}, "tue": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}, "wed": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}, "thu": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}, "fri": {"start_hour": 21, "end_hour": 7, "end_day_offset": 1}}}'

# 禁约日期管理
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/disabled-dates'
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/disabled-dates' \
  -H 'Content-Type: application/json' \
  -d '{"date": "2026-07-16", "reason": "服务升级"}'
curl -s -X DELETE 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/reservations/admin/disabled-dates/2026-07-16'
```

---

## 二、模板管理

```bash
# 获取平台模板列表
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates?login_name=shanghai'

# 获取个人模板
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/my?login_name=shanghai'

# 管理员创建公共模板
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates' \
  -H 'Content-Type: application/json' \
  -d '{"id": "party-ppt", "name": "党建模板", "file_url": "minio/path"}'

# 管理员更新模板
curl -s -X PUT 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/party-ppt' \
  -H 'Content-Type: application/json' \
  -d '{"is_public": true}'

# 上传个人模板（zip文件）
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/upload' \
  -F 'file=@/path/to/template.zip' \
  -F 'name=我的模板' \
  -F 'login_name=shanghai'

# 删除个人模板
curl -s -X DELETE 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/{template_id}?login_name=shanghai'

# 查询用户模板权限
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/permissions/shanghai'

# 授予模板权限
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/permissions?login_name=shanghai&template_key=party-ppt'

# 撤销模板权限
curl -s -X DELETE 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/templates/permissions?login_name=shanghai&template_key=party-ppt'
```

---

## 三、限额管理

```bash
# 查询用户月度用量
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/tasks/user/shanghai/monthly-completed'

# 管理员调整用户额度
curl -s -X POST 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/tasks/admin/user/shanghai/quota' \
  -H 'Content-Type: application/json' \
  -d '{"monthly_limit": 50, "remaining_this_month": 30}'

# 查看用户任务历史
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/tasks/user/shanghai?limit=50&offset=0'

# 查看用户统计
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/tasks/user/shanghai/stats'

# 查看用户运行中任务数
curl -s 'http://eaip-chn-slb-7006.bocomm.com/ppt_agent/api/tasks/user/shanghai/running-count'
```

---

## 四、配置字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `slot_limit` | int | 预约名额上限 |
| `start_hour` | NUMERIC(5,1) | 窗口开始时间，如 21.5 = 21:30 |
| `start_day_offset` | int | 窗口开始的日期偏移，0=当天 |
| `end_hour` | NUMERIC(5,1) | 窗口结束时间 |
| `end_day_offset` | int | 窗口结束的日期偏移，1=次日 |
| `disabled` | bool | 是否禁用预约 |
| `reason` | string | 禁约原因 |

**执行窗口计算**：
```
window_start = 当天00:00 + start_day_offset天 + start_hour小时
window_end   = 当天00:00 + end_day_offset天 + end_hour小时
```

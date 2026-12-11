# Win11Calendar Native

一个仿 Windows 11 通知中心日历风格的桌面待办工具。原生透明无边框窗口，常驻桌面右下角，**不调用浏览器、不劫持系统时钟**。

## 功能

- **原生风格日历卡片**：浅色/深色主题，8 种强调色，圆角半透明背景与自绘阴影，可拖动位置
- **农历与节气**：显示农历日期、二十四节气、法定节日
- **法定节假日**：每半年自动更新，支持右键标记排休 / 补班
- **待办管理**：按日期添加、编辑、勾选完成、删除，支持设置提醒时间
- **到点提醒**：默认提前 15 分钟，使用系统通知（Toast）弹出
- **托盘支持**：单击显示 / 隐藏，右键菜单可切换置顶、退出
- **最小化按钮**：右上角横线按钮可隐藏窗口，点击托盘图标恢复
- **开机自启**：设置面板中一键开启/关闭（写入当前用户注册表启动项）

## 界面

窗口默认悬浮在桌面右下角，**不置顶**——打开其他程序时会正常被覆盖，不再遮挡工作窗口。需要时常驻最前可在设置中开启「置顶悬浮」。

## 运行

需要 Python 3.10+：

```bash
pip install PyQt5 lunar_python
python app.py
```

## 打包为单文件 exe

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name Win11CalendarNative --icon app.ico --add-data "app.ico;." --clean app.py
```

生成的 exe 约 36 MB，无需安装 Python 或浏览器即可运行。

## 数据存储

数据保存在用户目录，不随源码上传：

- `%APPDATA%\Win11Calendar\tasks.json` — 待办
- `%APPDATA%\Win11Calendar\settings.json` — 主题、提醒、置顶等设置
- `%APPDATA%\Win11Calendar\holidays.json` — 节假日缓存与自定义排休

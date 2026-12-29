# Forest Atlas 练习项目调研

## 推荐项目

推荐使用 [pallets/itsdangerous](https://github.com/pallets/itsdangerous) 作为 Forest Atlas 的入门测试项目。

依据 GitHub 仓库当前浅克隆内容：项目包含约 15 个 Python 文件，源码集中在 `src/itsdangerous`，模块包括 `encoding`、`serializer`、`signer`、`timed` 和 `url_safe`，并配有独立测试模块。这个规模可以展示模块、类、函数、导入和调用关系，同时不会像大型框架一样产生过多图谱噪声。

来源：

- GitHub 仓库：https://github.com/pallets/itsdangerous
- README：https://github.com/pallets/itsdangerous/blob/main/README.md
- 本地下载提交：`672971d66a2ef9f85151e53283113f33d642dabd`

## 本地结果

使用 Forest Atlas 的 Python 静态解析器对桌面副本进行扫描，得到 15 个 Python 文件、完整覆盖率；项目包含源码与测试，适合先看整体关系，再聚焦 `src/itsdangerous`。

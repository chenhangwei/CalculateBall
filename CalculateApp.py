#region 导入必要的包
"""
CalculateApp - 系留浮空器（球形气球 / 流线形飞艇）设计计算软件

物理计算见 aerostat_physics.py：
- 浮力：标准大气压力 + 场地实测温度，气体质量守恒、超压力高度排气
- 风：10 m 参考风压 × GB 50009 高度变化系数 × 空气密度比
- 系留：缆绳分段积分（自重 + 横流风阻），平均风求姿态、阵风求峰值拉力
"""
from Sphere import Sphere
from Airship import Airship
from calc_controller import (
    AirShipAuxRatioManualEdit, AirShipCalculate, AirShipCalculateRealTime, AirShipSizeEditingFinished,
    AirShipSizeManualEdit, ResetAirShipAuxRatioMode, ResetSphereAuxRatioMode, SphereAuxRatioManualEdit,
    SphereCalculate, SphereCalculateRealTime, SphereSizeEditingFinished, SphereSizeManualEdit,
    apply_recommended_size, bind as bind_calculator, drag_report,
)
from ui_layout import build_page, update_wind_mode_rows
import calc_controller
import page_state
import report_export
import diagrams
import table_tools
import material_db
import sys 
import math 
from PyQt5.QtWidgets import QAbstractButton # 补充导入 

import webbrowser
import logging                                        
from PyQt5 import QtWidgets # 补充导入
from PyQt5.QtWidgets import QApplication, QMainWindow,QWidget,QMessageBox, QDialog, QVBoxLayout, QTableView, QDialogButtonBox, QCheckBox, QLabel, QHBoxLayout, QButtonGroup, QRadioButton, QAction, QLineEdit, QTextEdit, QToolButton, QSizePolicy, QGroupBox, QPushButton, QComboBox, QHeaderView, QAbstractScrollArea, QAbstractItemView, QFileDialog   # import必要的包
from PyQt5.QtGui import QIcon
from PyQt5.QtCore import Qt,QModelIndex, QTime, QTimer, QSize
import datetime
import ui_form # import GUI的.py文件
from apply_zebra_stripes import apply_zebra_stripes  # 导入斑马纹效果

from ManageWind import ManageWind    #ManageWind
from Wind import Wind #Wind

from ManageFilm import ManageFilm    #ManageFilm
from Film import Film #Film

from ManageCable import ManageCable    #ManageCable
from Cable import Cable #Cable

from ManageTube import ManageTube    #ManageTube
from Tube import Tube #Tube

from PyQt5.QtCore import QUrl

import os
import ctypes
from ctypes import windll, byref, c_int

# 主题配置
current_theme = 'auto'  # 'light', 'dark', 'auto'
auto_theme_enabled = True

ABOUT_HTML_TEMPLATE = """
<div style='font-family: "Microsoft YaHei"; font-size: 10pt; line-height: 1.6; color: {main_color};'>
    <p align='center'><b>本软件专为气球与飞艇设计与计算开发</b></p>
    <p><b>主要功能包括：</b></p>
    <ul style='margin-top: 0px; margin-bottom: 10px;'>
        <li>气球/飞艇几何参数计算</li>
        <li>膜材、缆绳、管材等材料选型与管理</li>
        <li>浮升力、载荷及飞行性能实时评估</li>
        <li>自动化生成计算报告</li>
    </ul>
    <p><b>使用步骤：</b></p>
    <ol style='margin-top: 0px; margin-bottom: 10px;'>
        <li>在“材料管理”页维护基础数据</li>
        <li>在“气球计算”或“飞艇计算”页输入设计参数</li>
        <li>实时查看计算结果与评估结论</li>
    </ol>
    <p align='center' style='margin-top: 20px; color: {footer_color};'>欢迎使用本软件，本软件还在持续更新创作中<br>
    本软件采用Python编写，界面部分采用Qt Creator 编写</p>
</div>
"""

# 定义日间主题样式
LIGHT_THEME = """
QWidget {
    font-family: "Microsoft YaHei";
    font-size: 10pt;
}
QWidget#Widget {
    background-color: #f8f9fa;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #dee2e6;
    border-radius: 8px;
    margin-top: 12px;
    margin-bottom: 4px;
    padding: 10px 8px 8px 8px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0px 8px;
    background-color: #ffffff;
    color: #1976d2;
    font-size: 12px;
    font-weight: bold;
}
QLabel {
    color: #495057;
    padding: 1px 6px 1px 0px;
    min-height: 26px;
    max-height: 26px;
    line-height: 26px;
}
QLabel[objectName*="Section"] {
    color: #1976d2;
    font-size: 12px;
    font-weight: bold;
    padding: 4px 0px;
    margin-bottom: 2px;
    min-height: 26px;
    max-height: 26px;
}
QLineEdit {
    background-color: #ffffff;
    color: #212529;
    border: 1px solid #ced4da;
    border-radius: 4px;
    padding: 2px 8px;
    padding-right: 22px;
    margin: 1px 0px;
    min-height: 26px;
}
QLineEdit:read-only {
    background-color: #e9ecef;
    color: #6c757d;
    border: 1px solid #dee2e6;
}
QLineEdit:disabled {
    background-color: #e9ecef;
    color: #9aa0a6;
    border: 1px solid #dee2e6;
}
QLabel:disabled {
    color: #9aa0a6;
}
QTextEdit[objectName$="ConclusionLineEdit"] {
    background-color: #e9ecef;
    color: #6c757d;
    border: 1px solid #dee2e6;
    border-radius: 4px;
    padding: 0px 4px;
}
QLineEdit:focus {
    border: 2px solid #1976d2;
    background-color: #f0f8ff;
}
QLineEdit#SphereDiameterLineEdit,
QLineEdit#SphereRatioLineEdit,
QLineEdit#AirShipLengthLineEdit,
QLineEdit#AirShipDLRatioLineEdit,
QLineEdit#AirShipCenterRatioLineEdit,
QLineEdit#SphereAltitudeLineEdit,
QLineEdit#SphereTargetHeightLineEdit,
QLineEdit#SphereFilmUnitWeightLineEdit,
QLineEdit#SphereCableUnitWeightLineEdit,
QLineEdit#SphereAuxiliaryFilmUnitWeightLineEdit,
QLineEdit#SphereCustomerLoadLineEdit,
QLineEdit#AirShipAltitudeLineEdit,
QLineEdit#AirShipTargetHeightLineEdit,
QLineEdit#AirShipFilmUnitWeightLineEdit,
QLineEdit#AirShipCableUnitWeightLineEdit,
QLineEdit#AirShipAuxiliaryFilmUnitWeightLineEdit,
QLineEdit#AirShipCustomerLoadLineEdit,
QLineEdit#SphereFillFractionLineEdit,
QLineEdit#AirShipFillFractionLineEdit {
    background-color: #fff8e1;
    border: 2px solid #ff9800;
    color: #e65100;
    font-weight: 500;
}
QComboBox {
    background-color: #ffffff;
    color: #212529;
    border: 1px solid #ced4da;
    border-radius: 4px;
    padding: 2px 8px;
    margin: 1px 0px;
    min-height: 26px;
    max-height: 26px;
}
QComboBox:focus {
    border: 2px solid #1976d2;
    background-color: #f0f8ff;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #212529;
    selection-background-color: #e3f2fd;
    selection-color: #1976d2;
    border: 1px solid #ced4da;
}
/* 斑马纹效果 - 偶数行 */
QLabel[row="even"],
QCheckBox[row="even"],
QLineEdit[row="even"],
QComboBox[row="even"],
QPushButton[row="even"] {
    background-color: #d0e4ff;
    margin: 0px;
    padding-top: 2px;
    padding-bottom: 2px;
}
/* 斑马纹效果 - 奇数行 */
QLabel[row="odd"],
QCheckBox[row="odd"],
QLineEdit[row="odd"],
QComboBox[row="odd"],
QPushButton[row="odd"] {
    background-color: #f5f5f5;
    margin: 0px;
    padding-top: 2px;
    padding-bottom: 2px;
}
QLabel[subSpec="true"] {
    color: #475569;
    font-size: 9pt;
}
/* 强制覆盖斑马纹样式的按钮 */
QPushButton[objectName*="Query"],
QPushButton[objectName*="Apply"],
QPushButton[objectName*="Add"],
QPushButton[objectName*="Delete"],
QPushButton[objectName*="Update"],
QPushButton[objectName*="UpData"] {
    min-width: 0px;
    padding: 4px 8px;
    background-color: #1976d2;
    color: #ffffff;
    border: none;
    margin: 0px; /* Reset margin */
}
QPushButton[objectName*="Query"]:hover,
QPushButton[objectName*="Apply"]:hover,
QPushButton[objectName*="Add"]:hover,
QPushButton[objectName*="Delete"]:hover,
QPushButton[objectName*="Update"]:hover,
QPushButton[objectName*="UpData"]:hover {
    background-color: #1565c0;
}
/* 输入框和下拉框保持原有的左右padding */
QLineEdit[row] {
    padding-left: 8px;
    padding-right: 22px;
}
QComboBox[row] {
    padding-left: 8px;
    padding-right: 8px;
}
/* 只读输入框保持原样式 */
QLineEdit[row="even"]:read-only {
    background-color: #b8d4f1;
}
QLineEdit[row="odd"]:read-only {
    background-color: #e0e0e0;
}
/* 聚焦状态保持统一 */
QLineEdit[row]:focus,
QComboBox[row]:focus {
    background-color: #f0f8ff;
    border: 2px solid #1976d2;
}
QComboBox[objectName*="QueryWind"],
QComboBox[objectName*="QueryFilm"],
QComboBox[objectName*="QueryCable"],
QComboBox[objectName*="QueryTube"] {
    background-color: #fff8e1;
    border: 2px solid #ff9800;
    color: #e65100;
}
QLineEdit[objectName*="Query"] {
}
QPushButton {
    background-color: #1976d2;
    color: #ffffff;
    border-radius: 4px;
    padding: 0px 12px;
    border: none;
    font-weight: 500;
    min-height: 26px;
    max-height: 26px;
}
QPushButton[objectName*="Query"],
QPushButton[objectName*="Apply"],
QPushButton[objectName*="Add"],
QPushButton[objectName*="Delete"],
QPushButton[objectName*="Update"],
QPushButton[objectName*="UpData"] {
    min-width: 0px;
    padding: 4px 8px;
    background-color: #1976d2;
    color: #ffffff;
    border: none;
}
QPushButton:hover {
    background-color: #1565c0;
}
QPushButton:pressed {
    background-color: #0d47a1;
}
QTabWidget::pane {
    border: 1px solid #dee2e6;
    background-color: #ffffff;
    border-radius: 4px;
}
QTabBar::tab {
    background-color: #e9ecef;
    color: #495057;
    padding: 6px 14px;
    border: 1px solid #dee2e6;
    margin: 2px;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #1976d2;
    font-weight: bold;
    border-bottom: 3px solid #1976d2;
}
/* 校核明细二级工况分项：独立胶囊分段导航，与上方主步骤页签形成明显层级区分 */
QTabWidget[subTabs="true"]::pane {
    border: 1px solid #d5e1ee;
    border-top: 2px solid #1976d2;
    background-color: #ffffff;
    border-radius: 6px;
    margin-top: 4px;
}
QTabWidget[subTabs="true"]::tab-bar {
    left: 2px;
}
QTabBar[subTabs="true"] {
    background-color: #eef4fb;
    border: 1px solid #cfddec;
    border-radius: 8px;
    padding: 3px;
}
QTabBar[subTabs="true"]::tab {
    background-color: transparent;
    color: #475569;
    border: none;
    border-radius: 6px;
    padding: 5px 14px;
    margin: 1px 2px;
    font-weight: 500;
}
QTabBar[subTabs="true"]::tab:hover {
    background-color: #dce9f8;
    color: #1e3a8a;
}
QTabBar[subTabs="true"]::tab:selected {
    background-color: #1976d2;
    color: #ffffff;
    font-weight: bold;
    border: none;
    border-bottom: none;
}
QToolTip {
    background-color: #fffbe6;
    color: #212529;
    border: 1px solid #c9b458;
    padding: 4px 6px;
    font-size: 10pt;
}
QTableView {
    background-color: #ffffff;
    alternate-background-color: #f1f3f5;
    color: #212529;
    gridline-color: #dee2e6;
}
QHeaderView::section {
    background-color: #f8f9fa;
    color: #495057;
    padding: 5px;
    border: 1px solid #dee2e6;
    font-weight: 600;
}
"""

# 定义夜间主题样式
DARK_THEME = """
QWidget {
    font-family: "Microsoft YaHei";
    font-size: 10pt;
}
QWidget#Widget {
    background-color: #181818;
}
QScrollArea {
    background-color: #181818;
    border: none;
}
QWidget#scrollAreaWidgetContents_2 {
    background-color: #181818;
}
/* 修复标签页内部页面的背景色 */
QTabWidget QWidget {
    background-color: #181818;
}
/* 修复滚动条样式 */
QScrollBar:vertical {
    border: none;
    background: #181818;
    width: 12px;
    margin: 0px 0px 0px 0px;
}
QScrollBar::handle:vertical {
    background: #424242;
    min-height: 20px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: #616161;
}
QScrollBar::add-line:vertical {
    height: 0px;
    subcontrol-position: bottom;
    subcontrol-origin: margin;
}
QScrollBar::sub-line:vertical {
    height: 0px;
    subcontrol-position: top;
    subcontrol-origin: margin;
}
QScrollBar:horizontal {
    border: none;
    background: #181818;
    height: 12px;
    margin: 0px 0px 0px 0px;
}
QScrollBar::handle:horizontal {
    background: #424242;
    min-width: 20px;
    border-radius: 6px;
}
QScrollBar::handle:horizontal:hover {
    background: #616161;
}
QScrollBar::add-line:horizontal {
    width: 0px;
    subcontrol-position: right;
    subcontrol-origin: margin;
}
QScrollBar::sub-line:horizontal {
    width: 0px;
    subcontrol-position: left;
    subcontrol-origin: margin;
}
/* 修复角落控件背景 */
QAbstractScrollArea::corner {
    background: #181818;
    border: none;
}
QGroupBox {
    background-color: #252525;
    border: 1px solid #3a3a3a;
    border-radius: 8px;
    margin-top: 12px;
    margin-bottom: 4px;
    padding: 10px 8px 8px 8px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0px 8px;
    background-color: #252525;
    color: #64b5f6;
    font-size: 12px;
    font-weight: bold;
}
QLabel {
    color: #b0bec5;
    padding: 1px 6px 1px 0px;
    min-height: 26px;
    max-height: 26px;
    line-height: 26px;
}
QLabel[objectName*="Section"] {
    color: #64b5f6;
    font-size: 12px;
    font-weight: bold;
    padding: 4px 0px;
    margin-bottom: 2px;
    min-height: 26px;
    max-height: 26px;
}
QLineEdit {
    background-color: #2d2d2d;
    color: #eceff1;
    border: 1px solid #424242;
    border-radius: 4px;
    padding: 2px 8px;
    padding-right: 22px;
    margin: 1px 0px;
    min-height: 26px;
}
QLineEdit:read-only {
    background-color: #1e1e1e;
    color: #90a4ae;
    border: 1px solid #3a3a3a;
}
QLineEdit:disabled {
    background-color: #1e1e1e;
    color: #6c757d;
    border: 1px solid #333333;
}
QLabel:disabled {
    color: #6c757d;
}
QTextEdit[objectName$="ConclusionLineEdit"] {
    background-color: #1e1e1e;
    color: #90a4ae;
    border: 1px solid #3a3a3a;
    border-radius: 4px;
    padding: 0px 4px;
}
QLineEdit:focus {
    border: 2px solid #64b5f6;
    background-color: #1e3a5f;
}
QLineEdit#SphereDiameterLineEdit,
QLineEdit#SphereRatioLineEdit,
QLineEdit#AirShipLengthLineEdit,
QLineEdit#AirShipDLRatioLineEdit,
QLineEdit#AirShipCenterRatioLineEdit,
QLineEdit#SphereAltitudeLineEdit,
QLineEdit#SphereTargetHeightLineEdit,
QLineEdit#SphereFilmUnitWeightLineEdit,
QLineEdit#SphereCableUnitWeightLineEdit,
QLineEdit#SphereAuxiliaryFilmUnitWeightLineEdit,
QLineEdit#SphereCustomerLoadLineEdit,
QLineEdit#AirShipAltitudeLineEdit,
QLineEdit#AirShipTargetHeightLineEdit,
QLineEdit#AirShipFilmUnitWeightLineEdit,
QLineEdit#AirShipCableUnitWeightLineEdit,
QLineEdit#AirShipAuxiliaryFilmUnitWeightLineEdit,
QLineEdit#AirShipCustomerLoadLineEdit,
QLineEdit#SphereFillFractionLineEdit,
QLineEdit#AirShipFillFractionLineEdit {
    background-color: #3e2723;
    border: 2px solid #ff9800;
    color: #ffb74d;
    font-weight: 500;
}
QComboBox {
    background-color: #2d2d2d;
    color: #eceff1;
    border: 1px solid #424242;
    border-radius: 4px;
    padding: 2px 8px;
    margin: 1px 0px;
    min-height: 26px;
    max-height: 26px;
}
QComboBox:focus {
    border: 2px solid #64b5f6;
    background-color: #1e3a5f;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: #2d2d2d;
    color: #eceff1;
    selection-background-color: #1e3a5f;
    selection-color: #64b5f6;
    border: 1px solid #424242;
}
/* 斑马纹效果 - 偶数行 */
QLabel[row="even"],
QCheckBox[row="even"],
QLineEdit[row="even"],
QComboBox[row="even"],
QPushButton[row="even"] {
    background-color: #353941;
    margin: 0px;
    padding-top: 2px;
    padding-bottom: 2px;
}
/* 斑马纹效果 - 奇数行 */
QLabel[row="odd"],
QCheckBox[row="odd"],
QLineEdit[row="odd"],
QComboBox[row="odd"],
QPushButton[row="odd"] {
    background-color: #2a2d31;
    margin: 0px;
    padding-top: 2px;
    padding-bottom: 2px;
}
QLabel[subSpec="true"] {
    color: #94a3b8;
    font-size: 9pt;
}
/* 强制覆盖斑马纹样式的按钮 */
QPushButton[objectName*="Query"],
QPushButton[objectName*="Apply"],
QPushButton[objectName*="Add"],
QPushButton[objectName*="Delete"],
QPushButton[objectName*="Update"],
QPushButton[objectName*="UpData"] {
    min-width: 0px;
    padding: 4px 8px;
    background-color: #1976d2;
    color: #ffffff;
    border: none;
    margin: 0px;
}
QPushButton[objectName*="Query"]:hover,
QPushButton[objectName*="Apply"]:hover,
QPushButton[objectName*="Add"]:hover,
QPushButton[objectName*="Delete"]:hover,
QPushButton[objectName*="Update"]:hover,
QPushButton[objectName*="UpData"]:hover {
    background-color: #1e88e5;
}
/* 输入框和下拉框保持原有的左右padding */
QLineEdit[row] {
    padding-left: 8px;
    padding-right: 22px;
}
QComboBox[row] {
    padding-left: 8px;
    padding-right: 8px;
}
/* 只读输入框保持原样式 */
QLineEdit[row="even"]:read-only {
    background-color: #424751;
}
QLineEdit[row="odd"]:read-only {
    background-color: #373a3f;
}
/* 聚焦状态保持统一 */
QLineEdit[row]:focus,
QComboBox[row]:focus {
    background-color: #1e3a5f;
    border: 2px solid #64b5f6;
}
QComboBox[objectName*="QueryWind"],
QComboBox[objectName*="QueryFilm"],
QComboBox[objectName*="QueryCable"],
QComboBox[objectName*="QueryTube"] {
    background-color: #3e2723;
    border: 2px solid #ff9800;
    color: #ffb74d;
}
QLineEdit[objectName*="Query"] {
}
QPushButton {
    background-color: #1976d2;
    color: #ffffff;
    border-radius: 4px;
    padding: 0px 12px;
    border: none;
    font-weight: 500;
    min-height: 26px;
    max-height: 26px;
}
QPushButton[objectName*="Query"],
QPushButton[objectName*="Apply"],
QPushButton[objectName*="Add"],
QPushButton[objectName*="Delete"],
QPushButton[objectName*="Update"],
QPushButton[objectName*="UpData"] {
    min-width: 0px;
    padding: 4px 8px;
    background-color: #1976d2;
    color: #ffffff;
    border: none;
}
QPushButton:hover {
    background-color: #1e88e5;
}
QPushButton:pressed {
    background-color: #0d47a1;
}
/* 修复标签页背景 */
QTabWidget {
    background-color: #181818;
}
QTabWidget::pane {
    border: 1px solid #3a3a3a;
    background-color: #252525;
    border-radius: 4px;
}
QTabBar {
    background-color: #181818;
}
QTabBar::tab {
    background-color: #1e1e1e;
    color: #90a4ae;
    padding: 6px 14px;
    border: 1px solid #3a3a3a;
    margin: 2px;
}
QTabBar::tab:selected {
    background-color: #252525;
    color: #64b5f6;
    font-weight: bold;
    border-bottom: 3px solid #64b5f6;
}
/* 校核明细二级工况分项：深色主题独立胶囊分段导航 */
QTabWidget[subTabs="true"]::pane {
    border: 1px solid #334155;
    border-top: 2px solid #3b82f6;
    background-color: #252525;
    border-radius: 6px;
    margin-top: 4px;
}
QTabWidget[subTabs="true"]::tab-bar {
    left: 2px;
}
QTabBar[subTabs="true"] {
    background-color: #1a2230;
    border: 1px solid #2e3d54;
    border-radius: 8px;
    padding: 3px;
}
QTabBar[subTabs="true"]::tab {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-radius: 6px;
    padding: 5px 14px;
    margin: 1px 2px;
    font-weight: 500;
}
QTabBar[subTabs="true"]::tab:hover {
    background-color: #263348;
    color: #e2e8f0;
}
QTabBar[subTabs="true"]::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: bold;
    border: none;
    border-bottom: none;
}
/* 修复表格左上角按钮 */
QTableCornerButton::section {
    background-color: #1e1e1e;
    border: 1px solid #3a3a3a;
    color: #b0bec5;
}
QToolTip {
    background-color: #fffbe6;
    color: #212529;
    border: 1px solid #c9b458;
    padding: 4px 6px;
    font-size: 10pt;
}
QTableView {
    background-color: #252525;
    alternate-background-color: #2f2f2f;
    color: #eceff1;
    gridline-color: #3a3a3a;
}
QHeaderView::section {
    background-color: #1e1e1e;
    color: #b0bec5;
    padding: 5px;
    border: 1px solid #3a3a3a;
    font-weight: 600;
}
QCheckBox {
    color: #eceff1;
}
QRadioButton {
    color: #eceff1;
}
QListWidget, QTextBrowser, QTextEdit {
    background-color: #1e1e1e;
    color: #cfd8dc;
    border: 1px solid #3a3a3a;
}
QDoubleSpinBox, QSpinBox {
    background-color: #2d2d2d;
    color: #eceff1;
    border: 1px solid #424242;
    border-radius: 4px;
    min-height: 24px;
}
"""

def get_theme_style():
    """根据当前设置返回应用的主题样式"""
    global current_theme, auto_theme_enabled
    
    if current_theme == 'light':
        return LIGHT_THEME
    elif current_theme == 'dark':
        return DARK_THEME
    elif current_theme == 'auto' and auto_theme_enabled:
        # 自动模式：6:00-18:00 使用日间主题，其他时间使用夜间主题
        current_hour = QTime.currentTime().hour()
        if 6 <= current_hour < 18:
            return LIGHT_THEME
        else:
            return DARK_THEME
    else:
        return DARK_THEME  # 默认使用夜间主题

def apply_theme():
    """应用主题到主窗口"""
    global MainWindow, ui
    if MainWindow:
        style = get_theme_style()
        MainWindow.setStyleSheet(style)
        
        # 设置Windows标题栏颜色
        is_dark = (style == DARK_THEME)
        diagrams.set_dark(is_dark)
        if 'ui' in globals() and hasattr(ui, 'DesignStudioPage'):
            ui.DesignStudioPage.set_dark(is_dark)
        for canvas in MainWindow.findChildren(diagrams.Canvas):
            canvas.update()
        try:
            hwnd = int(MainWindow.winId())
            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            set_window_attribute = windll.dwmapi.DwmSetWindowAttribute
            value = c_int(1 if is_dark else 0)
            set_window_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, byref(value), ctypes.sizeof(value))
            
            # 强制刷新标题栏
            windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027) # SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
        except Exception as e:
            pass

        # 设置表格左上角按钮文字
        if 'ui' in globals():
            table_views = [ui.WindTableView, ui.FilmTableView, ui.CableTableView, ui.TubeTableView]
            for tv in table_views:
                if tv:
                    btn = tv.findChild(QAbstractButton)
                    if btn:
                        btn.setText("序号")
                        # 确保文字颜色正确
                        if is_dark:
                            btn.setStyleSheet("color: #b0bec5; font-weight: bold; border: 1px solid #3a3a3a; background-color: #1e1e1e;")
                        else:
                            btn.setStyleSheet("")

            # 更新关于页面的文字颜色
            if hasattr(ui, 'textBrowser_About'):
                if is_dark:
                    main_color = "#eceff1"
                    footer_color = "#b0bec5"
                else:
                    main_color = "#000000"
                    footer_color = "#666666"
                import i18n
                tpl = i18n.ABOUT_HTML_EN if i18n.get_lang() == "en" else ABOUT_HTML_TEMPLATE
                ui.textBrowser_About.setHtml(tpl.format(main_color=main_color, footer_color=footer_color))

        # 重新应用斑马纹效果
        if 'ui' in globals():
            apply_zebra_stripes(ui)
            # 强制刷新样式
            MainWindow.style().unpolish(MainWindow)
            MainWindow.style().polish(MainWindow)
            MainWindow.update()

def set_theme_light():
    """设置为日间主题"""
    global current_theme
    current_theme = 'light'
    apply_theme()

def set_theme_dark():
    """设置为夜间主题"""
    global current_theme
    current_theme = 'dark'
    apply_theme()

def set_theme_auto():
    """设置为自动切换"""
    global current_theme
    current_theme = 'auto'
    apply_theme()

def toggle_auto_theme(enabled):
    """切换自动主题开关"""
    global auto_theme_enabled, current_theme
    auto_theme_enabled = enabled
    if enabled:
        current_theme = 'auto'
    apply_theme()

def check_auto_theme_update():
    """定时检查是否需要自动更新主题（仅在自动模式下）"""
    if current_theme == 'auto' and auto_theme_enabled:
        apply_theme()

#endregion
#region 定义日志
logging.basicConfig(level=logging.DEBUG,
                    format='%(asctime)s %(filename)s[line:%(lineno)d] %(levelname)s %(message)s',
                    filename='CalculateApp.log',
                    filemode='w')
#endregion
#region 实例化管理类
manageWind= ManageWind()#实列化风压管理类
manageWind.createWindTable("WindTable")

manageFilm= ManageFilm()#实列化膜材管理类
manageFilm.createFilmTable("FilmTable")

manageCable= ManageCable()#实列化缆绳管理类
manageCable.createCableTable("CableTable")

manageTube= ManageTube()#实列化管材管理类
manageTube.createTubeTable("TubeTable")
#endregion

#region 球体计算
def SphereDivideNumberCalculate():#球体开片评估
    try: 
        if ui.SphereDiameterLineEdit.text()=="" or ui.SphereDiameterLineEdit.text().strip()=="":
            return
        if ui.SphereRatioLineEdit.text()=="": 
            ui.SphereRatioLineEdit.setText("1")
        diameter = float(ui.SphereDiameterLineEdit.text())
        calc_controller.sync_divide_number("Sphere", diameter)
    except ValueError:
        logging.error("请输入正确的数值") 
#endregion
#region 飞艇计算
def AirShipDivideNumberCalculate():#飞艇开片评估
    try:
        if ui.AirShipLengthLineEdit.text()=="" or ui.AirShipLengthLineEdit.text().strip()=="":
            return
        if ui.AirShipDLRatioLineEdit.text()=="": 
            ui.AirShipDLRatioLineEdit.setText("0.25")
        airShipDiameter = float(ui.AirShipLengthLineEdit.text()) * float(ui.AirShipDLRatioLineEdit.text())
        calc_controller.sync_divide_number("AirShip", airShipDiameter)
    except ValueError:
        logging.error("请输入正确的数值") 
#endregion
#region 风速管理
def QueryWind():#风压查询 
    try: 
        windLevel = ui.QueryWindComboBox.currentText()
        data=manageWind.selectWind('WindTable','*',windLevel)
        ui.QueryWindNameLineEdit.setText(str(data[0][2]))
        ui.QueryWindSpeedLineEdit.setText(str(data[0][3]))
        ui.QueryWindPressureLineEdit.setText(str(data[0][4]))
    except ValueError:
       logging.error("请输入正确的数值")  
def ManageInsertWind(): 
   try:
        wind=Wind(0,0,'清风',0,0)
        wind.level = int(ui.QueryWindComboBox.currentText())    
        wind.name = ui.QueryWindNameLineEdit.text()
        wind.speed = float(ui.QueryWindSpeedLineEdit.text())   
        wind.pressure=float(ui.QueryWindPressureLineEdit.text())
        reply=QMessageBox.question(MainWindow, '提示', '是否确认添加？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if  reply==QMessageBox.Yes:
            manageWind.insertWind('WindTable',wind)
            ManageQueryWind()
   except Exception as e:
       logging.error(e)
def ManageDeleteWind():
    try:
        reply=QMessageBox.question(MainWindow, '提示', '是否确认删除？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if  reply==QMessageBox.Yes:
            manageWind.deleteWind('WindTable',int(ui.QueryWindComboBox.currentText()))
            ManageQueryWind()
    except Exception as e:
       logging.error(e)
def ManageUpdateWind():
   try:
     wind=Wind(0,0,'清风',0,0)
     wind.level = int(ui.QueryWindComboBox.currentText())    
     wind.name = ui.QueryWindNameLineEdit.text()
     wind.speed = float(ui.QueryWindSpeedLineEdit.text())   
     wind.pressure=float(ui.QueryWindPressureLineEdit.text())
     reply=QMessageBox.question(MainWindow, '提示', '是否确认修改？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
     if reply==QMessageBox.Yes:
        manageWind.updateWind('WindTable',wind)
        ManageQueryWind()
   except Exception as e:
       logging.error(e)
def ManageQueryWind(): 
    try:
        headers=['编号','等级','名称','速度(m/s)','压强(Kg/㎡)']
        data=manageWind.selectAllWind('WindTable',headers) 
        ui.WindTableView.setModel(data)
        ui.WindTableView.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    except Exception as e:
       logging.error(e)
def SelectionChangedWind(index: QModelIndex):
    try:
          if index.isValid():
              row=index.row()
              windModel=ui.WindTableView.model()
              columns=windModel.columnCount()
              rowData=[]
              for i in range(columns):
                  index=windModel.index(row,i)
                  data=windModel.data(index,Qt.DisplayRole)
                  rowData.append(data)            
              ui.QueryWindComboBox.setCurrentText(str(rowData[1]))
              ui.QueryWindNameLineEdit.setText(str(rowData[2]))
              ui.QueryWindSpeedLineEdit.setText(str(rowData[3]))
              ui.QueryWindPressureLineEdit.setText(str(rowData[4]))
    except Exception as e:
       logging.error(e)

#endregion 
#region 膜材管理
def QueryFilm():#膜材查询
    
    try:
        manufacture = ui.QueryFilmManufactureComboBox.currentText()
        material = ui.QueryFilmMaterialComboBox.currentText()
        thickness = ui.QueryFilmThicknessComboBox.currentText()
        data=manageFilm.selectFilm('FilmTable','*',manufacture,material,_thickness_key(thickness))
        if len(data)>0:
            ui.QueryFilmUnitWeightLineEdit.setText(_cell_text(data[0][4]))
            ui.QueryFilmBreakingForceWarpLineEdit.setText(_cell_text(data[0][5]))
            ui.QueryFilmBreakingForceWeftLineEdit.setText(_cell_text(data[0][6]))
            ui.QueryFilmTearStrengthWarpLineEdit.setText(_cell_text(data[0][7]))
            ui.QueryFilmTearStrengthWeftLineEdit.setText(_cell_text(data[0][8]))
            ui.QueryFilmPeelStrengthWarpLineEdit.setText(_cell_text(data[0][9]))
            ui.QueryFilmPeelStrengthWeftLineEdit.setText(_cell_text(data[0][10]))
            ui.QueryFilmElongateWarpLineEdit.setText(_cell_text(data[0][11]))
            ui.QueryFilmElongateWeftLineEdit.setText(_cell_text(data[0][12]))
            ui.QueryFilmPermeabilityLineEdit.setText(_cell_text(data[0][13])) 
        else:
            ui.QueryFilmUnitWeightLineEdit.setText('NULL')
            ui.QueryFilmBreakingForceWarpLineEdit.setText('NULL')
            ui.QueryFilmBreakingForceWeftLineEdit.setText('NULL')
            ui.QueryFilmTearStrengthWarpLineEdit.setText('NULL')
            ui.QueryFilmTearStrengthWeftLineEdit.setText('NULL')
            ui.QueryFilmPeelStrengthWarpLineEdit.setText('NULL')
            ui.QueryFilmPeelStrengthWeftLineEdit.setText('NULL')
            ui.QueryFilmElongateWarpLineEdit.setText('NULL')
            ui.QueryFilmElongateWeftLineEdit.setText('NULL')
            ui.QueryFilmPermeabilityLineEdit.setText('NULL')
    except ValueError:
       logging.error("请输入正确的数值")  
def _thickness_key(text):
    """厚度下拉框文本 → 数值；空或无数据返回 None（库中存 NULL）。"""
    try:
        return float(text) or None
    except (TypeError, ValueError):
        return None


def _cell_text(value):
    return "" if value is None else str(value)


def _set_combo(combo, value):
    """让下拉框显示记录的值：数值按大小匹配（“1”即 1.0），没有对应选项时补一个，避免停留在旧值。"""
    if value is None:
        combo.setCurrentIndex(-1)
        return
    text = f"{value:g}" if isinstance(value, float) else str(value)
    for index in range(combo.count()):
        item = combo.itemText(index)
        try:
            same = float(item) == float(value)
        except ValueError:
            same = item == text
        if same:
            combo.setCurrentIndex(index)
            return
    combo.addItem(text)
    combo.setCurrentIndex(combo.count() - 1)


def _film_from_form():
    """读取膜材表单并校验；缺数据的项存为空，非法输入抛 ValueError。"""
    film = Film()
    film.manufacture = ui.QueryFilmManufactureComboBox.currentText().strip()
    film.material = ui.QueryFilmMaterialComboBox.currentText().strip()
    if not film.manufacture or not film.material:
        raise ValueError("请填写产家和材质")
    film.thickness = material_db.parse_optional(ui.QueryFilmThicknessComboBox.currentText(), "厚度 mm", 10)
    for name, label, maximum in (
            ("unitWeight", "克重", 10), ("breakingForceWarp", "经向抗拉强度", 100000),
            ("breakingForceWeft", "纬向抗拉强度", 100000), ("tearStrengthWarp", "经向撕裂强度", 100000),
            ("tearStrengthWeft", "纬向撕裂强度", 100000), ("peelStrengthWarp", "经向剥离负荷", 100000),
            ("peelStrengthWeft", "纬向剥离负荷", 100000), ("elongateWarp", "经向断裂伸长率", 500),
            ("elongateWeft", "纬向断裂伸长率", 500), ("permeability", "透氦率", 100)):
        widget_name = f"QueryFilm{name[0].upper()}{name[1:]}LineEdit"
        setattr(film, name, material_db.parse_optional(getattr(ui, widget_name).text(), label, maximum))
    return film


def _matched_row_id(view, key):
    """表单对应的记录编号：优先取表格中选中且规格相符的行；只有一条相符时取它；有多条时要求先点选。

    key 为 {列号: 值}。没有相符记录时抛 ValueError。
    """
    model = view.model()

    def value(row, column):
        return model.data(model.index(row, column), Qt.DisplayRole)

    def same(row):
        return all(value(row, column) == expected for column, expected in key.items())

    rows = [row for row in range(model.rowCount()) if same(row)]
    current = view.selectionModel().currentIndex() if view.selectionModel() else QModelIndex()
    if current.isValid() and current.row() in rows:
        return value(current.row(), 0)
    if len(rows) == 1:
        return value(rows[0], 0)
    raise ValueError("库中没有这条记录" if not rows else f"有 {len(rows)} 条同规格记录，请先在表格中点选要处理的那一条")


def _confirm(text):
    return QMessageBox.question(MainWindow, '提示', text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


def _manage(action, work):
    """执行一次材料库写操作，校验或数据库错误弹窗说明。"""
    try:
        work()
    except Exception as e:
        logging.error(e)
        QMessageBox.warning(MainWindow, f'{action}失败', str(e))


def ManageInsertFilm():
    def work():
        film = _film_from_form()
        if _confirm('是否确认添加？'):
            manageFilm.insertFilm('FilmTable', film)
            ManageQueryFilm()

    _manage('添加', work)


def _selected_film_id():
    return _matched_row_id(ui.FilmTableView, {
        1: ui.QueryFilmManufactureComboBox.currentText(), 2: ui.QueryFilmMaterialComboBox.currentText(),
        3: _thickness_key(ui.QueryFilmThicknessComboBox.currentText())})


def ManageDeleteFilm():
    def work():
        row_id = _selected_film_id()
        if _confirm(f'是否确认删除编号 {row_id} 的膜材？'):
            material_db.delete_by_id(manageFilm.conn, 'FilmTable', row_id)
            ManageQueryFilm()

    _manage('删除', work)


def ManageUpdateFilm():
    def work():
        film = _film_from_form()
        row_id = _selected_film_id()
        if _confirm(f'是否确认修改编号 {row_id} 的膜材？'):
            manageFilm.updateFilm('FilmTable', film, row_id)
            ManageQueryFilm()

    _manage('修改', work)
def ManageQueryFilm(): 
    try:
        headers=['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        data=manageFilm.selectAllFilm('FilmTable',headers) 
        ui.FilmTableView.setModel(data)
        ui.FilmTableView.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    except Exception as e:
       logging.error(e)
def SelectionChangedFilm(index: QModelIndex):
    try:
          if index.isValid():
              row=index.row()
              filmModel=ui.FilmTableView.model()
              columns=filmModel.columnCount()
              rowData=[]
              for i in range(columns):
                  index=filmModel.index(row,i)
                  data=filmModel.data(index,Qt.DisplayRole)
                  rowData.append(data)            
              _set_combo(ui.QueryFilmManufactureComboBox, rowData[1])
              _set_combo(ui.QueryFilmMaterialComboBox, rowData[2])
              _set_combo(ui.QueryFilmThicknessComboBox, rowData[3])
              ui.QueryFilmUnitWeightLineEdit.setText(_cell_text(rowData[4]))
              ui.QueryFilmBreakingForceWarpLineEdit.setText(_cell_text(rowData[5]))
              ui.QueryFilmBreakingForceWeftLineEdit.setText(_cell_text(rowData[6]))
              ui.QueryFilmTearStrengthWarpLineEdit.setText(_cell_text(rowData[7]))
              ui.QueryFilmTearStrengthWeftLineEdit.setText(_cell_text(rowData[8]))
              ui.QueryFilmPeelStrengthWarpLineEdit.setText(_cell_text(rowData[9]))
              ui.QueryFilmPeelStrengthWeftLineEdit.setText(_cell_text(rowData[10]))
              ui.QueryFilmElongateWarpLineEdit.setText(_cell_text(rowData[11]))
              ui.QueryFilmElongateWeftLineEdit.setText(_cell_text(rowData[12]))
              ui.QueryFilmPermeabilityLineEdit.setText(_cell_text(rowData[13]))
    except Exception as e:
       logging.error(e)
#endregion
#region 缆绳部分
def QueryCable():#缆绳查询
    try: 
        material = ui.QueryCableMaterialComboBox.currentText()
        diameter = ui.QueryCableDiameterComboBox.currentText()
        data=manageCable.selectCable('CableTable','*',material,diameter)
        if len(data)>0:
            ui.QueryCableUnitWeightLineEdit.setText(_cell_text(data[0][3]))
            ui.QueryCableBreakingForceLineEdit.setText(_cell_text(data[0][4]))
        else:
            ui.QueryCableUnitWeightLineEdit.setText("NULL")
            ui.QueryCableBreakingForceLineEdit.setText("NULL")

    except ValueError:
       logging.error("请输入正确的数值")  
def _cable_from_form():
    cable = Cable()
    cable.material = ui.QueryCableMaterialComboBox.currentText().strip()
    if not cable.material:
        raise ValueError("请填写缆绳材质")
    cable.diameter = material_db.parse_required(ui.QueryCableDiameterComboBox.currentText(), "直径 mm", 200)
    cable.unitWeight = material_db.parse_required(ui.QueryCableUnitWeightLineEdit.text(), "米重 kg/m", 50)
    cable.breakingForce = material_db.parse_required(ui.QueryCableBreakingForceLineEdit.text(), "破断力 kgf", 1e6)
    return cable

def _selected_cable_id():
    return _matched_row_id(ui.CableTableView, {
        1: ui.QueryCableMaterialComboBox.currentText(),
        2: material_db.parse_required(ui.QueryCableDiameterComboBox.currentText(), "直径 mm")})

def ManageInsertCable():
    def work():
        cable = _cable_from_form()
        if _confirm('是否确认添加？'):
            manageCable.insertCable('CableTable', cable)
            ManageQueryCable()

    _manage('添加', work)

def ManageDeleteCable():
    def work():
        row_id = _selected_cable_id()
        if _confirm(f'是否确认删除编号 {row_id} 的缆绳？'):
            material_db.delete_by_id(manageCable.conn, 'CableTable', row_id)
            ManageQueryCable()

    _manage('删除', work)

def ManageUpdateCable():
    def work():
        cable = _cable_from_form()
        row_id = _selected_cable_id()
        if _confirm(f'是否确认修改编号 {row_id} 的缆绳？'):
            manageCable.updateCable('CableTable', cable, row_id)
            ManageQueryCable()

    _manage('修改', work)

def ManageQueryCable(): 
    try:
        headers=['编号','缆绳材质','缆绳直径(mm)','米重(Kg/m)','破断力(kgf)']
        data=manageCable.selectAllCable('CableTable',headers) 
        ui.CableTableView.setModel(data)
        ui.CableTableView.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    except Exception as e:
       logging.error(e)
def SelectionChangedCable(index: QModelIndex):
    try:
          if index.isValid():
              row=index.row()
              cableModel=ui.CableTableView.model()
              columns=cableModel.columnCount()
              rowData=[]
              for i in range(columns):
                  index=cableModel.index(row,i)
                  data=cableModel.data(index,Qt.DisplayRole)
                  rowData.append(data)                                      
              _set_combo(ui.QueryCableMaterialComboBox, rowData[1])
              _set_combo(ui.QueryCableDiameterComboBox, rowData[2])
              ui.QueryCableUnitWeightLineEdit.setText(_cell_text(rowData[3]))
              ui.QueryCableBreakingForceLineEdit.setText(_cell_text(rowData[4]))
    except Exception as e:
       logging.error(e)
# endregion
#region 管材部分
def QueryTube():#管材查询
    try: 
        material = ui.QueryTubeMaterialComboBox.currentText()
        diameter = ui.QueryTubeDiameterComboBox.currentText()
        thickness = ui.QueryTubeThicknessComboBox.currentText()
        data=manageTube.selectTube('TubeTable','*',material,diameter,thickness)
        if len(data)>0:           
            ui.QueryTubeUnitWeightLineEdit.setText(_cell_text(data[0][4]))
        else:
            ui.QueryTubeUnitWeightLineEdit.setText("NULL")    
    except ValueError:
       logging.error("请输入正确的数值")  
def _tube_from_form():
    tube = Tube()
    tube.material = ui.QueryTubeMaterialComboBox.currentText().strip()
    if not tube.material:
        raise ValueError("请填写管材材质")
    tube.diameter = material_db.parse_required(ui.QueryTubeDiameterComboBox.currentText(), "外径 mm", 1000)
    tube.thickness = material_db.parse_required(ui.QueryTubeThicknessComboBox.currentText(), "壁厚 mm", 100)
    if 2 * tube.thickness >= tube.diameter:
        raise ValueError("壁厚须小于外径的一半")
    tube.unitWeight = material_db.parse_required(ui.QueryTubeUnitWeightLineEdit.text(), "米重 kg/m", 100)
    return tube

def _selected_tube_id():
    return _matched_row_id(ui.TubeTableView, {
        1: ui.QueryTubeMaterialComboBox.currentText(),
        2: material_db.parse_required(ui.QueryTubeDiameterComboBox.currentText(), "外径 mm"),
        3: material_db.parse_required(ui.QueryTubeThicknessComboBox.currentText(), "壁厚 mm")})

def ManageInsertTube():
    def work():
        tube = _tube_from_form()
        if _confirm('是否确认添加？'):
            manageTube.insertTube('TubeTable', tube)
            ManageQueryTube()

    _manage('添加', work)

def ManageDeleteTube():
    def work():
        row_id = _selected_tube_id()
        if _confirm(f'是否确认删除编号 {row_id} 的管材？'):
            material_db.delete_by_id(manageTube.conn, 'TubeTable', row_id)
            ManageQueryTube()

    _manage('删除', work)

def ManageUpdateTube():
    def work():
        tube = _tube_from_form()
        row_id = _selected_tube_id()
        if _confirm(f'是否确认修改编号 {row_id} 的管材？'):
            manageTube.updateTube('TubeTable', tube, row_id)
            ManageQueryTube()

    _manage('修改', work)

def ManageQueryTube(): 
    try:
        headers=['编号','管材材质','管材规格(mm)','管材壁厚','米重(Kg/m)']
        data=manageTube.selectAllTube('TubeTable',headers) 
        ui.TubeTableView.setModel(data)
        ui.TubeTableView.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    except Exception as e:
       logging.error(e)
def SelectionChangedTube(index: QModelIndex):
    try:
          if index.isValid():
              row=index.row()
              tubeModel=ui.TubeTableView.model()
              columns=tubeModel.columnCount()
              rowData=[]
              for i in range(columns):
                  index=tubeModel.index(row,i)
                  data=tubeModel.data(index,Qt.DisplayRole)
                  rowData.append(data)            
              _set_combo(ui.QueryTubeMaterialComboBox, rowData[1])
              _set_combo(ui.QueryTubeDiameterComboBox, rowData[2])
              _set_combo(ui.QueryTubeThicknessComboBox, rowData[3])
              ui.QueryTubeUnitWeightLineEdit.setText(_cell_text(rowData[4]))
    except Exception as e:
       logging.error(e)
#endregion
#region 页面参数选择与应用

class SimpleTableSelectDialog(QDialog):
    def __init__(self, parent=None):
        super(SimpleTableSelectDialog, self).__init__(parent)
        self.setWindowTitle("选择数据")
        self.resize(900, 600) # 增加默认尺寸
        
        layout = QVBoxLayout(self)
        
        # 添加说明标签
        label = QLabel("请双击选择一行数据，或选中后点击确定：")
        label.setStyleSheet("font-weight: bold; color: #1976d2; margin-bottom: 5px;")
        layout.addWidget(label)
        
        self.tableView = QTableView(self)
        layout.addWidget(self.tableView)
        table_tools.attach(self.tableView, layout, layout.indexOf(self.tableView))
        
        # 美化表格
        self.tableView.setAlternatingRowColors(True) # 启用斑马纹
        self.tableView.setSelectionBehavior(QAbstractItemView.SelectRows) # 选中整行
        self.tableView.setSelectionMode(QAbstractItemView.SingleSelection) # 单选模式
        self.tableView.verticalHeader().setVisible(False) # 隐藏行号
        self.tableView.horizontalHeader().setStretchLastSection(True) # 最后一列拉伸
        self.tableView.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents) # 列宽自适应内容
        self.tableView.setEditTriggers(QAbstractItemView.NoEditTriggers) # 禁止编辑
        
        # 设置样式表
        self.tableView.setStyleSheet("""
            QTableView {
                background-color: #ffffff;
                alternate-background-color: #f5f5f5; /* 斑马纹颜色 */
                gridline-color: #e0e0e0;
                selection-background-color: #e3f2fd; /* 选中行背景色 */
                selection-color: #1976d2; /* 选中行文字颜色 */
                border: 1px solid #d0d0d0;
            }
            QHeaderView::section {
                background-color: #f8f9fa;
                padding: 6px;
                border: none;
                border-bottom: 2px solid #1976d2;
                font-weight: bold;
                color: #495057;
            }
            QTableView::item {
                padding: 5px;
            }
            QTableView::item:selected {
                background-color: #e3f2fd;
                color: #1976d2;
            }
        """)
        
        self.buttonBox = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        layout.addWidget(self.buttonBox)
        self.buttonBox.accepted.connect(self.accept)
        self.buttonBox.rejected.connect(self.reject)
        self.selected_row = None
        self.tableView.doubleClicked.connect(self.on_double_clicked)

    def on_double_clicked(self, index: QModelIndex):
        model = self.tableView.model()
        if not index.isValid() or model is None:
            return
        row = index.row()
        columns = model.columnCount()
        row_data = []
        for i in range(columns):
            idx = model.index(row, i)
            row_data.append(model.data(idx, Qt.DisplayRole))
        self.selected_row = row_data
        self.accept()

    def get_selected_row(self):
        if self.selected_row is not None:
            return self.selected_row
        model = self.tableView.model()
        if model is None:
            return None
        selection_model = self.tableView.selectionModel()
        if selection_model is None or not selection_model.hasSelection():
            return None
        index = selection_model.currentIndex()
        if not index.isValid():
            return None
        row = index.row()
        columns = model.columnCount()
        row_data = []
        for i in range(columns):
            idx = model.index(row, i)
            row_data.append(model.data(idx, Qt.DisplayRole))
        return row_data


def _safe_get_value(row, index):
    """从行数据中安全取值，过滤 NULL。"""
    try:
        if row is None or len(row) <= index:
            return None
        value = row[index]
        if value is None:
            return None
        text = str(value)
        if text == 'NULL':
            return None
        return text
    except Exception:
        return None


def _positive_number(text):
    try:
        return float(text) > 0
    except (TypeError, ValueError):
        return False


def _film_unit_weight(row):
    """所选膜材的克重文本；库中无数据（空或 0）时提示并返回 None，调用方不应用任何参数。"""
    if row is None:
        return None
    text = _safe_get_value(row, 4)
    if _positive_number(text):
        return text
    name = " ".join(filter(None, (_safe_get_value(row, 1), _safe_get_value(row, 2))))
    QMessageBox.warning(MainWindow, "膜材数据不全",
                        f"“{name}”在膜材库中没有克重数据，未应用任何参数。\n请先在膜材数据页面补全。")
    return None


def _apply_main_film(row, prefix):
    """主囊膜材：克重、强度、逸出率一起替换，库中缺失的项清空，不沿用上一种膜材的数值。"""
    weight = _film_unit_weight(row)
    if weight is None:
        return
    getattr(ui, f"{prefix}FilmUnitWeightLineEdit").setText(weight)
    missing = []
    strengths = [float(v) for v in (_safe_get_value(row, 5), _safe_get_value(row, 6)) if _positive_number(v)]
    # 经、纬取小值，N/5cm
    getattr(ui, f"{prefix}FilmStrengthLineEdit").setText("{:g}".format(min(strengths)) if strengths else "")
    if not strengths:
        missing.append("抗拉强度（已清空，膜材强度将显示为未校核）")
    permeability = _safe_get_value(row, 13)
    # 透氦率 L/(㎡·24h·atm) → 氦气逃逸率 m³/(㎡·天)（内外氦分压差按 1 atm）
    getattr(ui, f"{prefix}HeliumLeakageRateLineEdit").setText(
        "{:.4g}".format(float(permeability) / 1000.0) if _positive_number(permeability) else "0.002")
    if not _positive_number(permeability):
        missing.append("透氦率（氦气逃逸率改用默认估算值 0.002，有实测值请手动填写）")
    if missing:
        QMessageBox.information(MainWindow, "膜材数据不全", "所选膜材缺少：\n• " + "\n• ".join(missing))
    _record_source(prefix, "FilmSource", material_db.describe(row, 3))


def _apply_main_cable(row, prefix):
    """主系留缆：同步米重、直径、破断力。"""
    if row is None:
        return
    for index, name in ((3, "CableUnitWeight"), (2, "CableDiameter"), (4, "CableBreakingForce")):
        text = _safe_get_value(row, index)
        if text is not None:
            getattr(ui, f"{prefix}{name}LineEdit").setText(text)
    _record_source(prefix, "CableSource", material_db.describe(row, 2))


def _record_source(prefix, name, text):
    """须在相关参数写入之后调用：参数一变出处会被清空。"""
    widget = getattr(ui, f"{prefix}{name}LineEdit", None)
    if widget is not None:
        widget.setText(text)


def SphereSelectFilmFromDb():
    """气球页面：从膜材数据库选择克重。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            _apply_main_film(dialog.get_selected_row(), "Sphere")
    except Exception as e:
        logging.error(e)


def SphereSelectAuxFilmFromDb():
    """气球页面：从膜材数据库选择副气囊克重。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            text = _film_unit_weight(dialog.get_selected_row())
            if text is not None:
                ui.SphereAuxiliaryFilmUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def SphereSelectPocketSailFilmFromDb():
    """气球页面：从膜材数据库选择兜帆材质。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            text = _film_unit_weight(dialog.get_selected_row())
            if text is not None:
                ui.PocketSailMaterialLineEdit.setText(text)
    except Exception as e:
        logging.error(e)

def AirShipSelectFinSkinFilmFromDb():
    """飞艇页面：从膜材数据库选择尾翼蒙皮克重（如热缩膜）。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            text = _film_unit_weight(dialog.get_selected_row())
            if text is not None and hasattr(ui, "AirShipFinSkinUnitWeightLineEdit"):
                ui.AirShipFinSkinUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)

def SphereSelectWingSailFilmFromDb():
    """气球页面：从膜材数据库选择翼帆材质。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            text = _film_unit_weight(dialog.get_selected_row())
            if text is not None:
                ui.WingSailMaterialLineEdit.setText(text)
    except Exception as e:
        logging.error(e)

def SphereSelectWingSailRodFromDb():
    """气球页面：从管材数据库选择碳纤维杆米重。"""
    try:
        headers = ['编号','管材材质','管材规格(mm)','管材壁厚','米重(Kg/m)']
        dialog = SimpleTableSelectDialog()
        model = manageTube.selectAllTube('TubeTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            row = dialog.get_selected_row()
            text = _safe_get_value(row, 4)
            if text is not None:
                ui.WingSailRodUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)

def AirShipSelectFilmFromDb():
    """飞艇页面：从膜材数据库选择克重。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            _apply_main_film(dialog.get_selected_row(), "AirShip")
    except Exception as e:
        logging.error(e)


def AirShipSelectAuxFilmFromDb():
    """飞艇页面：从膜材数据库选择副气囊克重。"""
    try:
        headers = ['编号','产家','材质','厚度(mm)','克重(Kg/㎡)','抗拉强度-经(N/5cm)','抗拉强度-纬(N/5cm)','撕裂强度-径(N)','撕裂强度-纬(N)','剥离负荷-径(N/5cm)','剥离负荷-纬(N/5cm)','断裂伸长率-径（%)','断裂伸长率-纬（%)','透氦率（L/㎡*24h*atm）']
        dialog = SimpleTableSelectDialog()
        model = manageFilm.selectAllFilm('FilmTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            text = _film_unit_weight(dialog.get_selected_row())
            if text is not None:
                ui.AirShipAuxiliaryFilmUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def _select_wind_into(target_edit):
    """从风速数据库选择风速（速度列 m/s）并填入目标输入框。"""
    try:
        headers = ['编号','等级','名称','速度(m/s)','压强(Kg/㎡)']
        dialog = SimpleTableSelectDialog()
        model = manageWind.selectAllWind('WindTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            row = dialog.get_selected_row()
            text = _safe_get_value(row, 3)
            if text is not None and target_edit is not None:
                target_edit.setText(text)
    except Exception as e:
        logging.error(e)


def SphereSelectWindFromDb():
    """气球页面：从风速数据库选择工作风速。"""
    _select_wind_into(getattr(ui, "SphereWindPressureLineEdit", None))


def AirShipSelectWindFromDb():
    """飞艇页面：从风速数据库选择工作风速。"""
    _select_wind_into(getattr(ui, "AirShipWindPressureLineEdit", None))


def SphereSelectCableFromDb():
    """气球页面：从缆绳数据库选择主系留缆。"""
    try:
        headers = ['编号','缆绳材质','缆绳直径(mm)','米重(Kg/m)','破断力(kgf)']
        dialog = SimpleTableSelectDialog()
        model = manageCable.selectAllCable('CableTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            _apply_main_cable(dialog.get_selected_row(), "Sphere")
    except Exception as e:
        logging.error(e)


def SphereSelectNetBagCableFromDb():
    """气球页面：从缆绳数据库选择网兜缆绳材料（同步米重与直径）。"""
    try:
        headers = ['编号','缆绳材质','缆绳直径(mm)','米重(Kg/m)','破断力(kgf)']
        dialog = SimpleTableSelectDialog()
        model = manageCable.selectAllCable('CableTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            row = dialog.get_selected_row()
            diam = _safe_get_value(row, 2)
            unit_w = _safe_get_value(row, 3)
            if diam is not None and hasattr(ui, "SphereNetBagRopeDiameterLineEdit"):
                ui.SphereNetBagRopeDiameterLineEdit.setText(diam)
            if unit_w is not None and hasattr(ui, "SphereNetBagRopeUnitWeightLineEdit"):
                ui.SphereNetBagRopeUnitWeightLineEdit.setText(unit_w)
    except Exception as e:
        logging.error(e)


def AirShipSelectCableFromDb():
    """飞艇页面：从缆绳数据库选择主系留缆。"""
    try:
        headers = ['编号','缆绳材质','缆绳直径(mm)','米重(Kg/m)','破断力(kgf)']
        dialog = SimpleTableSelectDialog()
        model = manageCable.selectAllCable('CableTable', headers)
        dialog.tableView.setModel(model)
        if dialog.exec_() == QDialog.Accepted:
            _apply_main_cable(dialog.get_selected_row(), "AirShip")
    except Exception as e:
        logging.error(e)


def open_drag_dialog(prefix):
    """风阻系数选型模型：显示构成、依据曲线与影响因素，可写入或清除手动值。"""
    try:
        from drag_dialog import DragDialog
        (SphereCalculate if prefix == "Sphere" else AirShipCalculate)()
        report = drag_report(prefix)
        if report is None:
            return
        edit = getattr(ui, f"{prefix}DragCoefficientLineEdit")
        DragDialog(report, edit.setText, lambda: edit.setText(""), MainWindow).exec_()
    except Exception as e:
        logging.exception(e)


def ApplyWindToSphere():
    """管理页风速 -> 气球页面工作风速。"""
    try:
        text = _safe_get_value([ui.QueryWindSpeedLineEdit.text()], 0)
        if text is not None:
            ui.SphereWindPressureLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def ApplyWindToAirShip():
    """管理页风速 -> 飞艇页面工作风速。"""
    try:
        text = _safe_get_value([ui.QueryWindSpeedLineEdit.text()], 0)
        if text is not None:
            ui.AirShipWindPressureLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def ApplyFilmToSphere():
    """管理页膜材 -> 气球页面膜材克重。"""
    try:
        text = ui.QueryFilmUnitWeightLineEdit.text()
        if _positive_number(text):
            ui.SphereFilmUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def ApplyFilmToAirShip():
    """管理页膜材 -> 飞艇页面膜材克重。"""
    try:
        text = ui.QueryFilmUnitWeightLineEdit.text()
        if _positive_number(text):
            ui.AirShipFilmUnitWeightLineEdit.setText(text)
    except Exception as e:
        logging.error(e)


def _apply_query_cable(prefix):
    """管理页缆绳查询结果 -> 同步主系留缆米重、直径、破断力。"""
    unit_weight = _safe_get_value([ui.QueryCableUnitWeightLineEdit.text()], 0)
    if unit_weight is not None:
        getattr(ui, f"{prefix}CableUnitWeightLineEdit").setText(unit_weight)
    diameter = _safe_get_value([ui.QueryCableDiameterComboBox.currentText()], 0)
    if diameter is not None:
        getattr(ui, f"{prefix}CableDiameterLineEdit").setText(diameter)
    breaking = _safe_get_value([ui.QueryCableBreakingForceLineEdit.text()], 0)
    if breaking is not None:
        getattr(ui, f"{prefix}CableBreakingForceLineEdit").setText(breaking)
    _record_source(prefix, "CableSource", f"{ui.QueryCableMaterialComboBox.currentText()} {diameter}（缆绳库）")


def ApplyCableToSphere():
    """管理页缆绳 -> 气球页面主缆米重、直径、破断力。"""
    try:
        _apply_query_cable("Sphere")
    except Exception as e:
        logging.error(e)


def ApplyCableToAirShip():
    """管理页缆绳 -> 飞艇页面主缆米重、直径、破断力。"""
    try:
        _apply_query_cable("AirShip")
    except Exception as e:
        logging.error(e)

#endregion
#region 关于链接
def move_button_under_query(button, query_button):
    """Move a button to be under the query button"""
    if not button or not query_button:
        return
        
    # Remove from old layout
    if button.parentWidget() and button.parentWidget().layout():
        button.parentWidget().layout().removeWidget(button)
    
    # Set new parent
    button.setParent(query_button.parentWidget())
    
    # Add to new layout
    target_layout = query_button.parentWidget().layout()
    if target_layout:
        index = target_layout.indexOf(query_button)
        target_layout.insertWidget(index + 1, button)

def enhance_equipment_widgets(ui):
    """
    增强设备参数控件：
    1. 增加复选框（默认不勾选）
    2. 增加数量输入框（默认1）
    3. 增加单位标签（套）
    """
    equipment_list = [
        "NetBag", "RotateConnector", "ForceSensor", "Platform", 
        "AirFan", "SafetyValve", "EscapeValve", "PowerBoard", 
        "WindMeter", "ControlBox", "InflationPort", "ObservationWindow"
    ]
    
    def find_layout_containing_widget(layout, widget):
        if not layout: return None
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.widget() == widget:
                return layout
            if item.layout():
                res = find_layout_containing_widget(item.layout(), widget)
                if res: return res
        return None

    for name in equipment_list:
        line_edit_name = f"Sphere{name}LineEdit"
        if not hasattr(ui, line_edit_name):
            continue
            
        line_edit = getattr(ui, line_edit_name)
        
        # Find the layout containing this line edit
        # Start searching from the GroupBox layout
        # Note: Some items might be in different group boxes if UI changed, but usually in SphereLoad
        group_box = ui.groupBox_SphereLoad
        layout = find_layout_containing_widget(group_box.layout(), line_edit)
        
        if layout and isinstance(layout, QHBoxLayout):
            # 1. Add CheckBox at the beginning
            checkbox_name = f"Sphere{name}CheckBox"
            if hasattr(ui, checkbox_name): continue # Already added

            checkbox = QCheckBox()
            checkbox.setObjectName(checkbox_name)
            checkbox.setChecked(False) # Default unchecked
            # Insert at index 0
            layout.insertWidget(0, checkbox)
            setattr(ui, checkbox_name, checkbox)
            
            # 2. Add Quantity Input and Unit at the end
            qty_line_edit_name = f"Sphere{name}QuantityLineEdit"
            qty_line_edit = QLineEdit("1")
            qty_line_edit.setObjectName(qty_line_edit_name)
            qty_line_edit.setFixedWidth(50) # Small width for quantity
            qty_line_edit.setAlignment(Qt.AlignCenter)
            
            unit_label = QLabel("套")
            
            layout.addWidget(qty_line_edit)
            layout.addWidget(unit_label)
            setattr(ui, qty_line_edit_name, qty_line_edit)
            
            # Connect signals
            checkbox.stateChanged.connect(SphereCalculateRealTime)
            qty_line_edit.textChanged.connect(SphereCalculateRealTime)
            
            # Adjust stretches
            # Checkbox(0), Label(3), WeightEdit(4), WeightUnit(0), QtyEdit(1), QtyUnit(0)
            for i in range(layout.count()):
                layout.setStretch(i, 0)
            
            layout.setStretch(1, 3) # Label
            layout.setStretch(2, 4) # Weight Edit
            layout.setStretch(4, 1) # Qty Edit

def enhance_airship_equipment_widgets(ui):
    """
    Enhance Airship equipment widgets with CheckBox and Quantity input.
    """
    equipment_list = [
        "NetBag", "RotateConnector", "ForceSensor", "Platform", 
        "AirFan", "SafetyValve", "EscapeValve", "PowerBoard", 
        "WindMeter", "ControlBox", "InflationPort", "ObservationWindow"
    ]

    def find_layout_containing_widget(layout, widget):
        if layout is None: return None
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.widget() == widget:
                return layout
            if item.layout():
                res = find_layout_containing_widget(item.layout(), widget)
                if res: return res
        return None

    for name in equipment_list:
        line_edit_name = f"AirShip{name}LineEdit"
        if not hasattr(ui, line_edit_name):
            continue
            
        line_edit = getattr(ui, line_edit_name)
        
        # Find the layout containing this line edit
        # Start searching from the GroupBox layout
        group_box = ui.groupBox_AirShipLoad
        layout = find_layout_containing_widget(group_box.layout(), line_edit)
        
        if layout and isinstance(layout, QHBoxLayout):
            # 1. Add CheckBox at the beginning
            checkbox_name = f"AirShip{name}CheckBox"
            if hasattr(ui, checkbox_name): continue # Already added

            checkbox = QCheckBox()
            checkbox.setObjectName(checkbox_name)
            checkbox.setChecked(False) # Default unchecked
            # Insert at index 0
            layout.insertWidget(0, checkbox)
            setattr(ui, checkbox_name, checkbox)
            
            # 2. Add Quantity Input and Unit at the end
            qty_line_edit_name = f"AirShip{name}QuantityLineEdit"
            qty_line_edit = QLineEdit("1")
            qty_line_edit.setObjectName(qty_line_edit_name)
            qty_line_edit.setFixedWidth(50) # Small width for quantity
            qty_line_edit.setAlignment(Qt.AlignCenter)
            
            unit_label = QLabel("套")
            
            layout.addWidget(qty_line_edit)
            layout.addWidget(unit_label)
            setattr(ui, qty_line_edit_name, qty_line_edit)
            
            # Connect signals
            checkbox.stateChanged.connect(AirShipCalculateRealTime)
            qty_line_edit.textChanged.connect(AirShipCalculateRealTime)
            
            # Adjust stretches
            # Checkbox(0), Label(3), WeightEdit(4), WeightUnit(0), QtyEdit(1), QtyUnit(0)
            for i in range(layout.count()):
                layout.setStretch(i, 0)
            
            layout.setStretch(1, 3) # Label
            layout.setStretch(2, 4) # Weight Edit
            layout.setStretch(4, 1) # Qty Edit

def add_sail_widgets(ui):
    """在气球页面添加帆配置控件"""
    # 获取目标布局 (材料与结构参数组)
    target_group_box = ui.groupBox_SphereMaterial
    target_layout = target_group_box.layout()
    
    if not target_layout:
        logging.error("Could not find layout for groupBox_SphereMaterial")
        return

    # 1. 帆类型选择 (Radio Buttons)
    # 使用水平布局，并命名以启用斑马纹
    layout_type = QHBoxLayout()
    layout_type.setObjectName("horizontalLayout_SailType")
    ui.layout_SailType = layout_type
    
    label_type = QLabel("帆型:")
    ui.radio_NoSail = QRadioButton("无帆")
    ui.radio_PocketSail = QRadioButton("兜帆")
    ui.radio_WingSail = QRadioButton("翼帆")
    ui.radio_NoSail.setChecked(True)
    
    ui.sailButtonGroup = QButtonGroup(ui.SpherePage)
    ui.sailButtonGroup.addButton(ui.radio_NoSail, 0)
    ui.sailButtonGroup.addButton(ui.radio_PocketSail, 1)
    ui.sailButtonGroup.addButton(ui.radio_WingSail, 2)
    
    layout_type.addWidget(label_type)
    layout_type.addWidget(ui.radio_NoSail)
    layout_type.addWidget(ui.radio_PocketSail)
    layout_type.addWidget(ui.radio_WingSail)
    layout_type.addStretch()
    
    target_layout.addLayout(layout_type)
    
    # 辅助函数：创建标准单行参数布局 (Label + Edit + Unit)
    def create_param_row(label_text, line_edit, unit_text=""):
        row_layout = QHBoxLayout()
        row_layout.setObjectName("horizontalLayout_SailParam") # 统一命名前缀以启用斑马纹
        
        label = QLabel(label_text)
        row_layout.addWidget(label)
        
        row_layout.addWidget(line_edit)
        
        unit_label = QLabel(unit_text)
        row_layout.addWidget(unit_label)
            
        # 设置伸缩因子，保持与主界面一致 (4:6:1)
        row_layout.setStretch(0, 4)
        row_layout.setStretch(1, 6)
        row_layout.setStretch(2, 1)
             
        return row_layout

    # 2. 兜帆参数区域
    ui.widget_PocketSail = QWidget()
    layout_pocket = QVBoxLayout(ui.widget_PocketSail)
    layout_pocket.setContentsMargins(0, 0, 0, 0)
    layout_pocket.setSpacing(4) # 与主界面一致的间距
    
    # 兜帆面积比例
    ui.PocketSailAreaRatioLineEdit = QLineEdit("0.22")
    layout_pocket.addLayout(create_param_row("兜帆面积比例:", ui.PocketSailAreaRatioLineEdit))
    
    # 兜帆面积
    ui.PocketSailAreaLineEdit = QLineEdit()
    ui.PocketSailAreaLineEdit.setReadOnly(True)
    layout_pocket.addLayout(create_param_row("兜帆面积:", ui.PocketSailAreaLineEdit, "㎡"))
    
    # 兜帆材质
    ui.PocketSailMaterialLineEdit = QLineEdit("0.05")
    layout_pocket.addLayout(create_param_row("兜帆材质:", ui.PocketSailMaterialLineEdit, "Kg/㎡"))
    
    # 兜帆质量
    ui.PocketSailWeightLineEdit = QLineEdit()
    ui.PocketSailWeightLineEdit.setReadOnly(True)
    layout_pocket.addLayout(create_param_row("兜帆质量:", ui.PocketSailWeightLineEdit, "Kg"))
    
    # 气动系数以帆面积为参考面积
    ui.PocketSailLiftCoeffLineEdit = QLineEdit("0.3")
    ui.PocketSailLiftCoeffLineEdit.setToolTip("兜帆升力系数，典型 0.3～0.5")
    layout_pocket.addLayout(create_param_row("升力系数 CL:", ui.PocketSailLiftCoeffLineEdit))
    ui.PocketSailDragCoeffLineEdit = QLineEdit("0.1")
    ui.PocketSailDragCoeffLineEdit.setToolTip("兜帆阻力系数，典型 0.1～0.2")
    ui.PocketSailDragCoeffLineEdit.textChanged.connect(SphereCalculateRealTime)
    layout_pocket.addLayout(create_param_row("阻力系数 CD:", ui.PocketSailDragCoeffLineEdit))
    
    # 兜帆气动升力（目标高度平均风）
    ui.PocketSailLiftLineEdit = QLineEdit()
    ui.PocketSailLiftLineEdit.setReadOnly(True)
    layout_pocket.addLayout(create_param_row("兜帆气动升力:", ui.PocketSailLiftLineEdit, "kgf"))
    
    target_layout.addWidget(ui.widget_PocketSail)
    
    # 3. 翼帆参数区域
    ui.widget_WingSail = QWidget()
    layout_wing = QVBoxLayout(ui.widget_WingSail)
    layout_wing.setContentsMargins(0, 0, 0, 0)
    layout_wing.setSpacing(4)
    
    # 翼帆面积比例
    ui.WingSailAreaRatioLineEdit = QLineEdit("0.26")
    layout_wing.addLayout(create_param_row("翼帆面积比例:", ui.WingSailAreaRatioLineEdit))
    
    # 翼帆面积
    ui.WingSailAreaLineEdit = QLineEdit()
    ui.WingSailAreaLineEdit.setReadOnly(True)
    layout_wing.addLayout(create_param_row("翼帆面积:", ui.WingSailAreaLineEdit, "㎡"))
    
    # 翼帆材质
    ui.WingSailMaterialLineEdit = QLineEdit("0.05")
    layout_wing.addLayout(create_param_row("翼帆材质:", ui.WingSailMaterialLineEdit, "Kg/㎡"))
    
    # 翼帆质量
    ui.WingSailWeightLineEdit = QLineEdit()
    ui.WingSailWeightLineEdit.setReadOnly(True)
    layout_wing.addLayout(create_param_row("翼帆质量:", ui.WingSailWeightLineEdit, "Kg"))
    
    # 碳纤维杆长度
    ui.WingSailRodLengthLineEdit = QLineEdit()
    layout_wing.addLayout(create_param_row("碳纤维杆长度:", ui.WingSailRodLengthLineEdit, "m"))
    
    # 碳纤维杆米重
    ui.WingSailRodUnitWeightLineEdit = QLineEdit()
    layout_wing.addLayout(create_param_row("碳纤维杆米重:", ui.WingSailRodUnitWeightLineEdit, "Kg/m"))
    
    # 碳纤维杆质量
    ui.WingSailRodWeightLineEdit = QLineEdit()
    ui.WingSailRodWeightLineEdit.setReadOnly(True)
    layout_wing.addLayout(create_param_row("碳纤维杆质量:", ui.WingSailRodWeightLineEdit, "Kg"))
    
    ui.WingSailLiftCoeffLineEdit = QLineEdit("0.6")
    ui.WingSailLiftCoeffLineEdit.setToolTip("翼帆升力系数，典型 0.5～0.8")
    layout_wing.addLayout(create_param_row("升力系数 CL:", ui.WingSailLiftCoeffLineEdit))
    ui.WingSailDragCoeffLineEdit = QLineEdit("0.1")
    ui.WingSailDragCoeffLineEdit.setToolTip("翼帆阻力系数，典型 0.1～0.15")
    ui.WingSailDragCoeffLineEdit.textChanged.connect(SphereCalculateRealTime)
    layout_wing.addLayout(create_param_row("阻力系数 CD:", ui.WingSailDragCoeffLineEdit))
    
    # 翼帆气动升力（目标高度平均风）
    ui.WingSailLiftLineEdit = QLineEdit()
    ui.WingSailLiftLineEdit.setReadOnly(True)
    layout_wing.addLayout(create_param_row("翼帆气动升力:", ui.WingSailLiftLineEdit, "kgf"))
    
    target_layout.addWidget(ui.widget_WingSail)
    
    # 初始可见性
    ui.widget_PocketSail.setVisible(False)
    ui.widget_WingSail.setVisible(False)

    # 绑定切换事件
    def on_sail_type_changed(id, checked):
        if checked:
            ui.widget_PocketSail.setVisible(id == 1)
            ui.widget_WingSail.setVisible(id == 2)
            
            # 如果切换到翼帆且碳杆长度为空，则触发计算以填充默认值
            if id == 2 and not ui.WingSailRodLengthLineEdit.text():
                 SphereCalculateRealTime()
                 
            # 触发重算
            SphereCalculateRealTime()
            
    ui.sailButtonGroup.idToggled.connect(on_sail_type_changed)

def add_airship_tail_widgets(ui):
    """在飞艇页面创建尾翼参数控件（统一放入 widget_AirShipTail，由页面布局模块重新编排）。"""
    target_layout = ui.groupBox_AirShipMaterial.layout()
    if not target_layout:
        logging.error("Could not find layout for groupBox_AirShipMaterial")
        return

    def create_param_row(label_text, line_edit, unit_text=""):
        row_layout = QHBoxLayout()
        row_layout.setObjectName("horizontalLayout_TailParam")
        row_layout.addWidget(QLabel(label_text))
        row_layout.addWidget(line_edit)
        row_layout.addWidget(QLabel(unit_text))
        row_layout.setStretch(0, 4)
        row_layout.setStretch(1, 6)
        row_layout.setStretch(2, 1)
        return row_layout

    ui.widget_AirShipTail = QWidget()
    tail_layout = QVBoxLayout(ui.widget_AirShipTail)
    tail_layout.setContentsMargins(0, 0, 0, 0)
    tail_layout.setSpacing(4)

    ui.AirShipTailSurfaceAreaLineEdit = QLineEdit()
    ui.AirShipTailSurfaceAreaLineEdit.setReadOnly(True)
    tail_layout.addLayout(create_param_row("尾翼总表面积:", ui.AirShipTailSurfaceAreaLineEdit, "㎡"))
    ui.AirShipTailWeightLineEdit = QLineEdit()
    ui.AirShipTailWeightLineEdit.setReadOnly(True)
    tail_layout.addLayout(create_param_row("尾翼估算质量（参考）:", ui.AirShipTailWeightLineEdit, "kg"))
    ui.AirShipTailDragCoeffLineEdit = QLineEdit()
    ui.AirShipTailDragCoeffLineEdit.setPlaceholderText("自动（模型）")
    ui.AirShipTailDragCoeffLineEdit.setToolTip("留空由模型按尾翼雷诺数、厚度自动计算（约 0.008～0.015，参考面积为尾翼平面面积）；手动填写则覆盖")
    tail_layout.addLayout(create_param_row("尾翼阻力系数:", ui.AirShipTailDragCoeffLineEdit))
    target_layout.addWidget(ui.widget_AirShipTail)

    ui.AirShipTailDragCoeffLineEdit.textChanged.connect(AirShipCalculateRealTime)

def adjust_ui_layout(ui):
    """
    Adjust UI layout according to requirements
    """
    # Helper function to align labels in a groupbox
    def align_labels_in_groupbox(groupbox):
        layout = groupbox.layout()
        if not layout: return
        
        labels = []
        checked_rows = []
        is_ropes_group = groupbox.objectName().endswith("Ropes")
        cb_width = 24
        
        def find_row_labels(layout_item):
            if not layout_item: return
            l = layout_item.layout()
            
            # If item is a widget with a layout (e.g. container widget), use that layout
            if not l and layout_item.widget() and layout_item.widget().layout():
                l = layout_item.widget().layout()
                
            if isinstance(l, QHBoxLayout):
                if l.objectName() == "horizontalLayout_Section":
                    return
                # Check first item: either plain QLabel or QCheckBox + QLabel
                if l.count() > 0:
                    first = l.itemAt(0)
                    first_w = first.widget() if first else None
                    if isinstance(first_w, QLabel):
                        labels.append(first_w)
                    elif isinstance(first_w, QCheckBox) and l.count() > 1:
                        second = l.itemAt(1)
                        second_w = second.widget() if second else None
                        if isinstance(second_w, QLabel):
                            checked_rows.append((first_w, second_w))
                    # 拉点与吊索绳组：统一各列单位宽度与水平对齐，消除参差感
                    if is_ropes_group:
                        for k in range(1, l.count()):
                            w = l.itemAt(k).widget()
                            if isinstance(w, QLabel) and w not in labels:
                                txt = w.text().strip()
                                if txt in ("Kg/m", "kg/m"):
                                    w.setFixedWidth(44)
                                    w.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                                elif txt in ("Kg", "kg", "kgf", "mm"):
                                    w.setFixedWidth(36)
                                    w.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                                elif txt in ("m", "根", "个", "套"):
                                    w.setFixedWidth(26)
                                    w.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            elif isinstance(l, QVBoxLayout):
                # Recurse
                for i in range(l.count()):
                    find_row_labels(l.itemAt(i))
        
        # Start traversal
        for i in range(layout.count()):
            find_row_labels(layout.itemAt(i))
            
        if not labels and not checked_rows: return
        
        # Calculate max width across both plain label rows and checkbox+label rows
        max_width = 0
        for label in labels:
            width = label.fontMetrics().boundingRect(label.text()).width() + 20
            max_width = max(max_width, width)
        for _cb, label in checked_rows:
            width = cb_width + label.fontMetrics().boundingRect(label.text()).width() + 20
            max_width = max(max_width, width)
        
        # Apply aligned fixed width so the colon edge lines up vertically
        for label in labels:
            label.setFixedWidth(max_width)
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for cb, label in checked_rows:
            cb.setFixedWidth(cb_width)
            label.setFixedWidth(max(max_width - cb_width, 60))
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

    # 1. Fixed row height for SpherePage and AirshipPage
    pages = [ui.SpherePage, ui.AirshipPage]
    for page in pages:
        group_boxes = page.findChildren(QGroupBox)
        for gb in group_boxes:
            layout = gb.layout()
            if not layout: continue
            
            # Add stretch to pack items to top (fix row spacing)
            if isinstance(layout, QVBoxLayout):
                layout.addStretch(1)

            def fix_widgets_in_layout(l):
                if not l: return
                for i in range(l.count()):
                    item = l.itemAt(i)
                    if not item: continue
                    
                    child_l = item.layout()
                    # Handle widget with layout (e.g. container widget)
                    if not child_l and item.widget() and item.widget().layout():
                        child_l = item.widget().layout()
                        
                    if isinstance(child_l, QHBoxLayout):
                        for j in range(child_l.count()):
                            w_item = child_l.itemAt(j)
                            if w_item and w_item.widget():
                                w = w_item.widget()
                                sp = w.sizePolicy()
                                sp.setVerticalPolicy(QSizePolicy.Fixed)
                                # Allow QLineEdit to expand horizontally
                                if isinstance(w, QLineEdit):
                                    sp.setHorizontalPolicy(QSizePolicy.Expanding)
                                w.setSizePolicy(sp)
                    elif isinstance(child_l, QVBoxLayout):
                        fix_widgets_in_layout(child_l)

            fix_widgets_in_layout(layout)

    # 2. Hide "Apply to" buttons
    apply_buttons = [
        'WindApplySpherePushButton', 'WindApplyAirShipPushButton',
        'FilmApplySpherePushButton', 'FilmApplyAirShipPushButton',
        'CableApplySpherePushButton', 'CableApplyAirShipPushButton'
    ]
    
    for btn_name in apply_buttons:
        if hasattr(ui, btn_name):
            btn = getattr(ui, btn_name)
            btn.setVisible(False)

    # 3. Elastic Width
    # Iterate all widgets in scroll area
    widgets = ui.scrollAreaWidgetContents_2.findChildren(QWidget)
    for w in widgets:
        if isinstance(w, (QLineEdit, QComboBox)):
            # Check if widget belongs to Query Pages (Wind, Film, Cable, Tube)
            parent = w.parent()
            is_query_page = False
            while parent:
                if parent.objectName() in ["WindPage", "FilmPage", "CablePage", "TubePage"]:
                    is_query_page = True
                    break
                parent = parent.parent()
            
            if is_query_page:
                # For query pages, allow shrinking but keep a reasonable minimum width
                w.setMinimumWidth(60)
                # Use Preferred policy so they don't aggressively expand if not needed
                sp = w.sizePolicy()
                sp.setHorizontalPolicy(QSizePolicy.Preferred)
                w.setSizePolicy(sp)
            else:
                w.setMinimumWidth(0)
                # For other pages, allow full expansion
                w.setMaximumWidth(16777215)
                sp = w.sizePolicy()
                sp.setHorizontalPolicy(QSizePolicy.Expanding)
                w.setSizePolicy(sp)

        elif isinstance(w, QPushButton):
            # Don't force expand on buttons, let them be sized by content or specific rules
            pass

    # 4. Align Labels
    # Find all GroupBoxes in the main scroll area
    all_group_boxes = ui.scrollAreaWidgetContents_2.findChildren(QGroupBox)
    for gb in all_group_boxes:
        align_labels_in_groupbox(gb)

    # 5. Optimize Query Page Buttons
    
    # Helper to find layout containing widget
    def find_layout_containing_widget(layout, widget):
        if not layout: return None
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.widget() == widget:
                return layout
            if item.layout():
                res = find_layout_containing_widget(item.layout(), widget)
                if res: return res
        return None

    # A. Add/Delete/Update Buttons: Fixed Width, Right Aligned
    manage_button_names = [
        'WindAddPushButton', 'WindDeletedPushButton', 'WindUpdatePushButton',
        'FilmAddPushButton', 'FilmDeletePushButton', 'FilmUpDataPushButton',
        'CableAddPushButton', 'CableDeletePushButton', 'CableUpDataPushButton',
        'TubeAddPushButton', 'TubeDeletePushButton', 'TubeUpDataPushButton'
    ]
    
    # Track layouts we've already adjusted to avoid adding multiple stretches
    adjusted_layouts = set()

    for name in manage_button_names:
        if hasattr(ui, name):
            btn = getattr(ui, name)
            btn.setFixedWidth(100) # Unified width
            
            # Find parent layout
            parent = btn.parentWidget()
            if parent and parent.layout():
                target_layout = find_layout_containing_widget(parent.layout(), btn)
                if target_layout and isinstance(target_layout, QHBoxLayout):
                    if target_layout not in adjusted_layouts:
                        # Insert stretch at the beginning (index 0) to push buttons to the right
                        target_layout.insertStretch(0, 1)
                        target_layout.setSpacing(30) # Unified spacing
                        adjusted_layouts.add(target_layout)

    # 6. Optimize Query Page Input Layouts (Fix Stretches)
    # Iterate through Query Pages and fix the 4:6:1 stretch ratio to 0:1:0
    query_pages = [ui.WindPage, ui.FilmPage, ui.CablePage, ui.TubePage]
    for page in query_pages:
        # Find all QHBoxLayouts
        # We need to traverse the layout tree
        def fix_layout_stretches(layout):
            if not layout: return
            
            # Check if this is a QHBoxLayout with 3 items (Label, Input, Label)
            if isinstance(layout, QHBoxLayout) and layout.count() == 3:
                item0 = layout.itemAt(0)
                item1 = layout.itemAt(1)
                item2 = layout.itemAt(2)
                
                w0 = item0.widget()
                w1 = item1.widget()
                w2 = item2.widget()
                
                if isinstance(w0, QLabel) and isinstance(w1, (QLineEdit, QComboBox)) and isinstance(w2, QLabel):
                    # Found the pattern! Reset stretches.
                    layout.setStretch(0, 0) # Label: Auto
                    layout.setStretch(1, 1) # Input: Expand
                    layout.setStretch(2, 0) # Unit: Auto
            
            # Recurse
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item.layout():
                    fix_layout_stretches(item.layout())
        
        if page.layout():
            fix_layout_stretches(page.layout())


    # 7. Fix TableView Width Issue
    # Ensure TableViews don't force the window to be wide
    table_views = [ui.WindTableView, ui.FilmTableView, ui.CableTableView, ui.TubeTableView]
    for tv in table_views:
        if tv:
            tv.setMinimumWidth(0)
            # 设置表格最小高度为200px
            tv.setMinimumHeight(200)
            # 启用斑马纹效果
            tv.setAlternatingRowColors(True)
            
            sp = tv.sizePolicy()
            sp.setHorizontalPolicy(QSizePolicy.Expanding)
            tv.setSizePolicy(sp)
            # Ensure horizontal scrollbar appears if content is too wide, instead of expanding window
            tv.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)

def AboutLink():#关于链接
    url='https://github.com/chenhangwei/'
    webbrowser.open(url)

#region 主函数
if __name__ == "__main__":

    app = QApplication(sys.argv)                        
    MainWindow = QWidget()  
    MainWindow.width = 1480
    MainWindow.height = 920                  
    ui = ui_form.Ui_Widget()     # ui=GUI的py文件名.类名
    ui.setupUi(MainWindow)
    
    ui.label_322.setText("kgf")  # 缆绳破断力单位
    # 计算控制器绑定界面对象
    bind_calculator(ui)

    # 增强设备参数控件（复选框、数量）
    enhance_equipment_widgets(ui)
    enhance_airship_equipment_widgets(ui)
    
    # 动态添加帆配置控件
    add_sail_widgets(ui)
    
    # 动态添加飞艇尾翼参数控件
    add_airship_tail_widgets(ui)

    # 按“外形 / 场地气体浮力 / 重量 / 缆绳与风 / 校核结果”重组两个计算页面
    sphere_rows = build_page(ui, "Sphere", SphereCalculateRealTime)
    airship_rows = build_page(ui, "AirShip", AirShipCalculateRealTime)
    ui.SphereWindModeComboBox.currentIndexChanged.connect(
        lambda index: update_wind_mode_rows(ui, "Sphere", sphere_rows, index))
    ui.AirShipWindModeComboBox.currentIndexChanged.connect(
        lambda index: update_wind_mode_rows(ui, "AirShip", airship_rows, index))
    update_wind_mode_rows(ui, "Sphere", sphere_rows, ui.SphereWindModeComboBox.currentIndex())
    update_wind_mode_rows(ui, "AirShip", airship_rows, ui.AirShipWindModeComboBox.currentIndex())
    calc_controller.connect_diagrams()
    
    # 必填输入（橙色框）：去掉 ui_form 里的内联蓝色样式，由主题的橙色规则接管
    for _prefix in ("Sphere", "AirShip"):
        for _key in ("Altitude", "TargetHeight", "FilmUnitWeight", "CableUnitWeight", "AuxiliaryFilmUnitWeight",
                     "CustomerLoad", "FillFraction"):
            getattr(ui, f"{_prefix}{_key}LineEdit").setStyleSheet("")

    # 应用初始主题 (Ensure font and style are applied BEFORE calculating layout metrics)
    apply_theme()
    # Ensure style is polished so font metrics are accurate
    MainWindow.ensurePolished()
    
    # 调整UI布局（固定行高、移动按钮、弹性宽度、对齐标签）
    adjust_ui_layout(ui)
    # 输入框最小宽度，避免数字被截断（数量框为固定宽度，不受影响）
    for _page in (ui.SpherePage, ui.AirshipPage):
        for _edit in _page.findChildren(QLineEdit):
            if _edit.minimumWidth() != _edit.maximumWidth():
                _edit.setMinimumWidth(76)
    # 拉点/绳组克重输入框带有“…”按钮，需更宽
    for _prefix in ("Sphere", "AirShip"):
        for _name in ("PullPoint", "MoorPullPoint", "NosePullPoint", "NoseRope",
                      "MoorRope1", "MoorRope2", "MoorRope3", "MoorMainRope",
                      "TetherRope1", "TetherRope2", "TetherRope3"):
            _edit = getattr(ui, f"{_prefix}{_name}WeightLineEdit", None)
            if _edit is not None:
                _edit.setMinimumWidth(100)
    
    # 应用斑马纹效果（交替行背景色）
    # Re-apply zebra stripes to ensure moved buttons are covered
    apply_zebra_stripes(ui)
    
    # 创建定时器，每小时检查一次是否需要自动切换主题
    theme_timer = QTimer()
    theme_timer.timeout.connect(check_auto_theme_update)
    theme_timer.start(3600000)  # 3600000ms = 1小时

    # 为输入框添加内嵌按钮（默认“…”或指定短文字如“初选”）
    def add_select_action(line_edit, click_handler, tooltip, text="…"):
        """为LineEdit添加右侧内嵌按钮"""
        button = QToolButton(line_edit)
        button.setText(text)
        button.setToolTip(tooltip)
        button.setCursor(Qt.PointingHandCursor)
        wide = len(text) > 1
        font_px = 11 if wide else 14
        btn_w = 34 if wide else 18
        button.setStyleSheet(f"""
            QToolButton {{
                border: none;
                background: transparent;
                font-size: {font_px}px;
                font-weight: bold;
                padding: 0px 2px;
            }}
            QToolButton:hover {{
                background-color: rgba(66, 165, 245, 0.18);
                border-radius: 3px;
            }}
            QToolButton:disabled {{
                color: #9aa0a6;
                background: transparent;
            }}
        """)
        button.clicked.connect(click_handler)
        button.setFixedSize(QSize(btn_w, 18))

        # 调整输入框内边距以留出按钮空间
        line_edit.setTextMargins(0, 0, btn_w + 4, 0)
        
        # 将按钮定位到输入框右侧
        def update_button_position():
            button.move(line_edit.width() - button.width() - 3, 
                       (line_edit.height() - button.height()) // 2)
        
        # 保存原有的resizeEvent
        original_resize = line_edit.resizeEvent
        def new_resize_event(event):
            if original_resize:
                original_resize(event)
            update_button_position()
        line_edit.resizeEvent = new_resize_event
        
        update_button_position()
    
    # 创建缆绳选择回调函数的工厂
    def make_cable_select_handler(weight_edit, break_edit=None, dia_edit=None):
        """从缆绳库选型，同时把米重、直径（mm）与破断力（kgf）填入对应的输入框。"""
        if weight_edit is not None and weight_edit.objectName().endswith("WeightLineEdit"):
            if break_edit is None:
                break_edit = getattr(ui, weight_edit.objectName().replace("WeightLineEdit", "BreakLineEdit"), None)
            if dia_edit is None:
                dia_edit = getattr(ui, weight_edit.objectName().replace("WeightLineEdit", "DiaLineEdit"), None)

        def handler():
            try:
                headers = ['编号', '缆绳材质', '缆绳直径(mm)', '米重(Kg/m)', '破断力(kgf)']
                dialog = SimpleTableSelectDialog()
                model = manageCable.selectAllCable('CableTable', headers)
                dialog.tableView.setModel(model)
                if dialog.exec_() == QDialog.Accepted:
                    row = dialog.get_selected_row()
                    dia = _safe_get_value(row, 2)
                    if dia is not None and dia_edit is not None:
                        dia_edit.setText(dia)
                    text = _safe_get_value(row, 3)
                    if text is not None and weight_edit is not None:
                        weight_edit.setText(text)
                    breaking = _safe_get_value(row, 4)
                    if breaking is not None and break_edit is not None:
                        break_edit.setText(breaking)
            except Exception as e:
                logging.error(e)
        return handler
    
    # 气球页面内嵌按钮
    if hasattr(ui, "SphereFilmUnitWeightLineEdit"):
        add_select_action(ui.SphereFilmUnitWeightLineEdit, SphereSelectFilmFromDb, "从膜材数据库选择标准克重")
    if hasattr(ui, "SphereAuxiliaryFilmUnitWeightLineEdit"):
        add_select_action(ui.SphereAuxiliaryFilmUnitWeightLineEdit, SphereSelectAuxFilmFromDb, "从膜材数据库选择副气囊克重")
    if hasattr(ui, "SphereWindPressureLineEdit"):
        add_select_action(ui.SphereWindPressureLineEdit, SphereSelectWindFromDb, "从风速数据库选择工作风速")
    if hasattr(ui, "SphereSurvivalWindLineEdit"):
        add_select_action(ui.SphereSurvivalWindLineEdit, lambda: _select_wind_into(ui.SphereSurvivalWindLineEdit), "从风速数据库选择生存风速")
    if hasattr(ui, "SphereMoorWindLineEdit"):
        add_select_action(ui.SphereMoorWindLineEdit, lambda: _select_wind_into(ui.SphereMoorWindLineEdit), "从风速数据库选择锚泊风速")
    if hasattr(ui, "SphereCableUnitWeightLineEdit"):
        add_select_action(ui.SphereCableUnitWeightLineEdit, SphereSelectCableFromDb, "从缆绳数据库选择（同步米重、直径、破断力）")
    if hasattr(ui, "SphereNetBagRopeUnitWeightLineEdit"):
        add_select_action(ui.SphereNetBagRopeUnitWeightLineEdit, SphereSelectNetBagCableFromDb,
                          "从缆绳数据库选择网兜缆绳材料（同步米重与直径）")
    
    add_select_action(ui.SphereDiameterLineEdit, lambda: apply_recommended_size("Sphere"),
                      "按当前客户负载、高度、气温与风速智能初选气球直径", "初选")
    add_select_action(ui.AirShipLengthLineEdit, lambda: apply_recommended_size("AirShip"),
                      "按当前客户负载、高度、气温与风速智能初选飞艇长度", "初选")
    add_select_action(ui.SphereDragCoefficientLineEdit, lambda: open_drag_dialog("Sphere"), "风阻系数选型模型（依据与曲线）")
    add_select_action(ui.AirShipDragCoefficientLineEdit, lambda: open_drag_dialog("AirShip"), "风阻系数选型模型（依据与曲线）")

    # 气球与飞艇页面绳组内嵌选型按钮（仅米重框提供“…”选型，自动同步米重与破断力）
    _rope_select_labels = (
        ("MoorRope1", "锚泊支绳1"), ("MoorRope2", "锚泊支绳2"), ("MoorRope3", "锚泊支绳3"), ("MoorMainRope", "锚泊主绳"),
        ("TetherRope1", "系留支绳1"), ("TetherRope2", "系留支绳2"), ("TetherRope3", "系留支绳3"),
        ("NoseRope", "头锥拉绳"),
    )
    for _prefix in ("Sphere", "AirShip"):
        for _rope, _rlabel in _rope_select_labels:
            _w_edit = getattr(ui, f"{_prefix}{_rope}WeightLineEdit", None)
            _b_edit = getattr(ui, f"{_prefix}{_rope}BreakLineEdit", None)
            _d_edit = getattr(ui, f"{_prefix}{_rope}DiaLineEdit", None)
            if _w_edit is not None:
                add_select_action(_w_edit, make_cable_select_handler(_w_edit, _b_edit, _d_edit),
                                  f"从缆绳数据库选择{_rlabel}（同步米重、直径与破断力）")
    
    # 帆配置内嵌按钮
    if hasattr(ui, "PocketSailMaterialLineEdit"):
        add_select_action(ui.PocketSailMaterialLineEdit, SphereSelectPocketSailFilmFromDb, "从膜材数据库选择兜帆材质")
    if hasattr(ui, "WingSailMaterialLineEdit"):
        add_select_action(ui.WingSailMaterialLineEdit, SphereSelectWingSailFilmFromDb, "从膜材数据库选择翼帆材质")
    if hasattr(ui, "AirShipFinSkinUnitWeightLineEdit"):
        add_select_action(ui.AirShipFinSkinUnitWeightLineEdit, AirShipSelectFinSkinFilmFromDb,
                          "从膜材数据库选择尾翼蒙皮（如热缩膜 0.05 kg/㎡）")
    if hasattr(ui, "WingSailRodUnitWeightLineEdit"):
        add_select_action(ui.WingSailRodUnitWeightLineEdit, SphereSelectWingSailRodFromDb, "从管材数据库选择碳纤维杆米重")
    
    # 飞艇页面内嵌按钮
    if hasattr(ui, "AirShipFilmUnitWeightLineEdit"):
        add_select_action(ui.AirShipFilmUnitWeightLineEdit, AirShipSelectFilmFromDb, "从膜材数据库选择标准克重")
    if hasattr(ui, "AirShipAuxiliaryFilmUnitWeightLineEdit"):
        add_select_action(ui.AirShipAuxiliaryFilmUnitWeightLineEdit, AirShipSelectAuxFilmFromDb, "从膜材数据库选择副气囊克重")
    if hasattr(ui, "AirShipWindPressureLineEdit"):
        add_select_action(ui.AirShipWindPressureLineEdit, AirShipSelectWindFromDb, "从风速数据库选择工作风速")
    if hasattr(ui, "AirShipSurvivalWindLineEdit"):
        add_select_action(ui.AirShipSurvivalWindLineEdit, lambda: _select_wind_into(ui.AirShipSurvivalWindLineEdit), "从风速数据库选择生存风速")
    if hasattr(ui, "AirShipMoorWindLineEdit"):
        add_select_action(ui.AirShipMoorWindLineEdit, lambda: _select_wind_into(ui.AirShipMoorWindLineEdit), "从风速数据库选择锚泊风速")
    if hasattr(ui, "AirShipCableUnitWeightLineEdit"):
        add_select_action(ui.AirShipCableUnitWeightLineEdit, AirShipSelectCableFromDb, "从缆绳数据库选择（同步米重、直径、破断力）")

    # 隐藏原有的按钮（如果存在）
    if hasattr(ui, "SphereFilmSelectButton"):
        ui.SphereFilmSelectButton.hide()
    if hasattr(ui, "SphereWindSelectButton"):
        ui.SphereWindSelectButton.hide()
    if hasattr(ui, "SphereCableSelectButton"):
        ui.SphereCableSelectButton.hide()
    # 隐藏气球页面新增的缆绳按钮
    for btn_name in ["SphereMoorRope1SelectButton", "SphereMoorRope2SelectButton", "SphereMoorRope3SelectButton",
                     "SphereMoorMainRopeSelectButton", "SphereTetherRope1SelectButton", 
                     "SphereTetherRope2SelectButton", "SphereTetherRope3SelectButton"]:
        if hasattr(ui, btn_name):
            getattr(ui, btn_name).hide()
    if hasattr(ui, "AirShipFilmSelectButton"):
        ui.AirShipFilmSelectButton.hide()

    # 导出报告页（Word）与计算页的保存/打开数据按钮
    report_export.setup_report_page(ui)
    page_state.hooks.update(get_info=lambda: report_export.get_info(ui), set_info=lambda info: report_export.set_info(ui, info))
    for _prefix in ("Sphere", "AirShip"):
        getattr(ui, f"{_prefix}SaveDataButton").clicked.connect(lambda _=False, p=_prefix: studio.project.save(p))
        getattr(ui, f"{_prefix}OpenDataButton").clicked.connect(lambda _=False: studio.project.open())
    if hasattr(ui, "AirShipWindSelectButton"):
        ui.AirShipWindSelectButton.hide()
    if hasattr(ui, "AirShipCableSelectButton"):
        ui.AirShipCableSelectButton.hide()
    # 隐藏飞艇页面新增的缆绳按钮
    for btn_name in ["AirShipMoorRope1SelectButton", "AirShipMoorRope2SelectButton", "AirShipMoorRope3SelectButton",
                     "AirShipMoorMainRopeSelectButton", "AirShipTetherRope1SelectButton", 
                     "AirShipTetherRope2SelectButton", "AirShipTetherRope3SelectButton"]:
        if hasattr(ui, btn_name):
            getattr(ui, btn_name).hide()
    
    # 为管理页按钮设置文字
    if hasattr(ui, "WindApplySpherePushButton"):
        ui.WindApplySpherePushButton.setText("应用到气球工作风速")
        ui.WindApplySpherePushButton.setToolTip("将当前查询到的风速应用到气球页面的工作风速输入栏")
    if hasattr(ui, "WindApplyAirShipPushButton"):
        ui.WindApplyAirShipPushButton.setText("应用到飞艇工作风速")
        ui.WindApplyAirShipPushButton.setToolTip("将当前查询到的风速应用到飞艇页面的工作风速输入栏")
    if hasattr(ui, "FilmApplySpherePushButton"):
        ui.FilmApplySpherePushButton.setText("应用到气球膜材克重")
        ui.FilmApplySpherePushButton.setToolTip("将当前查询到的膜材克重应用到气球页面的膜材克重输入栏")
    if hasattr(ui, "FilmApplyAirShipPushButton"):
        ui.FilmApplyAirShipPushButton.setText("应用到飞艇膜材克重")
        ui.FilmApplyAirShipPushButton.setToolTip("将当前查询到的膜材克重应用到飞艇页面的膜材克重输入栏")
    if hasattr(ui, "CableApplySpherePushButton"):
        ui.CableApplySpherePushButton.setText("应用到气球缆绳克重")
        ui.CableApplySpherePushButton.setToolTip("将当前查询到的缆绳米重应用到气球页面的缆绳克重输入栏")
    if hasattr(ui, "CableApplyAirShipPushButton"):
        ui.CableApplyAirShipPushButton.setText("应用到飞艇缆绳克重")
        ui.CableApplyAirShipPushButton.setToolTip("将当前查询到的缆绳米重应用到飞艇页面的缆绳克重输入栏")

#region 按钮点击事件
    # ui.SpherePushButton.clicked.connect(SphereCalculate) # 球体计算 - 已移除，使用实时计算

    # ui.AirshipPushButton.clicked.connect(AirShipCalculate)# 飞艇计算 - 已移除，使用实时计算


    # ui.QueryWindPushButton.clicked.connect(QueryWind)# 风压查询
    ui.QueryWindPushButton.setVisible(False)
    ui.QueryWindComboBox.currentTextChanged.connect(QueryWind)

    # ui.QueryFilmPushButton.clicked.connect(QueryFilm)# 膜材查询
    ui.QueryFilmPushButton.setVisible(False)
    ui.QueryFilmManufactureComboBox.currentTextChanged.connect(QueryFilm)
    ui.QueryFilmMaterialComboBox.currentTextChanged.connect(QueryFilm)
    ui.QueryFilmThicknessComboBox.currentTextChanged.connect(QueryFilm)

    # ui.QueryCablePushButton.clicked.connect(QueryCable)# 缆绳查询
    ui.QueryCablePushButton.setVisible(False)
    ui.QueryCableMaterialComboBox.currentTextChanged.connect(QueryCable)
    ui.QueryCableDiameterComboBox.currentTextChanged.connect(QueryCable)

    # ui.QueryTubePushButton.clicked.connect(QueryTube)# 管材查询
    ui.QueryTubePushButton.setVisible(False)
    ui.QueryTubeMaterialComboBox.currentTextChanged.connect(QueryTube)
    ui.QueryTubeDiameterComboBox.currentTextChanged.connect(QueryTube)
    ui.QueryTubeThicknessComboBox.currentTextChanged.connect(QueryTube)

    ui.AboutCommandLinkButton.clicked.connect(AboutLink)# 关于链接
    
    # 主题切换信号绑定
    ui.radioButton_light_theme.clicked.connect(set_theme_light)
    ui.radioButton_dark_theme.clicked.connect(set_theme_dark)
    ui.radioButton_auto_theme.clicked.connect(set_theme_auto)
    ui.checkBox_auto_theme.stateChanged.connect(lambda state: toggle_auto_theme(state == 2))  # 2 = Qt.Checked

    # 关于页：中英文语言切换卡片
    import i18n
    frame_lang = QtWidgets.QFrame(ui.groupBox_7)
    frame_lang.setObjectName("frame_language")
    frame_lang.setFrameShape(QtWidgets.QFrame.StyledPanel)
    lang_lay = QHBoxLayout(frame_lang)
    lang_lay.setContentsMargins(15, 10, 15, 10)
    lang_lay.setSpacing(20)
    lbl_lang = QLabel("🌐 语言设置 / Language", frame_lang)
    lbl_lang.setStyleSheet("font-weight: bold;")
    ui.radioButton_lang_zh = QRadioButton("简体中文", frame_lang)
    ui.radioButton_lang_en = QRadioButton("English", frame_lang)
    lang_group = QButtonGroup(frame_lang)
    lang_group.addButton(ui.radioButton_lang_zh)
    lang_group.addButton(ui.radioButton_lang_en)
    lang_lay.addWidget(lbl_lang)
    lang_lay.addWidget(ui.radioButton_lang_zh)
    lang_lay.addWidget(ui.radioButton_lang_en)
    lang_lay.addStretch(1)
    ui.verticalLayout_7.addWidget(frame_lang)

    def set_language(code):
        i18n.set_lang(code)
        i18n.apply_language_to_tree(MainWindow)
        apply_theme()
        if hasattr(ui, "DesignStudioPage"):
            ui.DesignStudioPage.refresh_from_controller(ui.DesignStudioPage.active_prefix)
            i18n.apply_language_to_tree(ui.DesignStudioPage)
            ui.DesignStudioPage.refresh_navigation()
            ui.DesignStudioPage.view3d.canvas.update()

    ui.radioButton_lang_zh.clicked.connect(lambda: set_language("zh"))
    ui.radioButton_lang_en.clicked.connect(lambda: set_language("en"))
    saved_lang = i18n.load_saved_lang()
    ui.radioButton_lang_en.setChecked(saved_lang == "en")
    ui.radioButton_lang_zh.setChecked(saved_lang != "en")
  
    ui.WindAddPushButton.clicked.connect(ManageInsertWind)# 风压管理-添加
    ui.WindDeletedPushButton.clicked.connect(ManageDeleteWind)# 风压管理-删除
    ui.WindUpdatePushButton.clicked.connect(ManageUpdateWind)# 风压管理-修改
    # ui.WindQueryPushButton.clicked.connect(ManageQueryWind)# 风压管理-更新
    ui.WindQueryPushButton.setVisible(False)
    ManageQueryWind() # Initialize table
    ui.WindTableView.clicked.connect(SelectionChangedWind)# 风压管理-表格显示

    ui.FilmAddPushButton.clicked.connect(ManageInsertFilm)# 膜材管理-添加
    ui.FilmDeletePushButton.clicked.connect(ManageDeleteFilm)# 膜材管理-删除
    ui.FilmUpDataPushButton.clicked.connect(ManageUpdateFilm)# 膜材管理-修改
    # ui.FilmQueryPushButton.clicked.connect(ManageQueryFilm)# 膜材管理-更新
    ui.FilmQueryPushButton.setVisible(False)
    ManageQueryFilm() # Initialize table
    ui.FilmTableView.clicked.connect(SelectionChangedFilm)# 膜材管理-表格显示

    ui.CableAddPushButton.clicked.connect(ManageInsertCable)# 缆绳管理-添加
    ui.CableDeletePushButton.clicked.connect(ManageDeleteCable)# 缆绳管理-删除
    ui.CableUpDataPushButton.clicked.connect(ManageUpdateCable)# 缆绳管理-修改
    # ui.CableQueryPushButton.clicked.connect(ManageQueryCable)# 缆绳管理-更新
    ui.CableQueryPushButton.setVisible(False)
    ManageQueryCable() # Initialize table
    ui.CableTableView.clicked.connect(SelectionChangedCable)# 缆绳管理-表格显示

    # 管理页 -> 计算页 应用按钮
    ui.WindApplySpherePushButton.clicked.connect(ApplyWindToSphere)
    ui.WindApplyAirShipPushButton.clicked.connect(ApplyWindToAirShip)
    ui.FilmApplySpherePushButton.clicked.connect(ApplyFilmToSphere)
    ui.FilmApplyAirShipPushButton.clicked.connect(ApplyFilmToAirShip)
    ui.CableApplySpherePushButton.clicked.connect(ApplyCableToSphere)
    ui.CableApplyAirShipPushButton.clicked.connect(ApplyCableToAirShip)
    
    # 计算页行内"从数据库选择"按钮（已隐藏，使用内嵌按钮代替）
    # ui.SphereFilmSelectButton.clicked.connect(SphereSelectFilmFromDb)
    # ui.AirShipFilmSelectButton.clicked.connect(AirShipSelectFilmFromDb)
    # ui.SphereWindSelectButton.clicked.connect(SphereSelectWindFromDb)
    # ui.AirShipWindSelectButton.clicked.connect(AirShipSelectWindFromDb)
    # ui.TubeQueryPushButton.clicked.connect(ManageQueryTube)# 管材管理-更新 
    ui.TubeQueryPushButton.setVisible(False)
    ManageQueryTube() # Initialize tablemDb)
    # ui.AirShipCableSelectButton.clicked.connect(AirShipSelectCableFromDb)

    ui.TubeAddPushButton.clicked.connect(ManageInsertTube)# 管材管理-添加
    ui.TubeDeletePushButton.clicked.connect(ManageDeleteTube)# 管材管理-删除
    ui.TubeUpDataPushButton.clicked.connect(ManageUpdateTube)# 管材管理-修改
    ui.TubeQueryPushButton.clicked.connect(ManageQueryTube)# 管材管理-更新 
    ui.TubeTableView.clicked.connect(SelectionChangedTube)# 管材管理-表格显示

    # 输入框文本改变事件 - 实时评估
    ui.SphereDiameterLineEdit.textChanged.connect(SphereDivideNumberCalculate)  # 球体直径改变时自动评估开片数
    ui.AirShipLengthLineEdit.textChanged.connect(AirShipDivideNumberCalculate)  # 飞艇长度改变时自动评估开片数
    ui.AirShipDLRatioLineEdit.textChanged.connect(AirShipDivideNumberCalculate)  # 飞艇径长比改变时自动评估开片数
    if hasattr(ui, "SphereRollWidthLineEdit"):
        ui.SphereRollWidthLineEdit.textChanged.connect(SphereDivideNumberCalculate)
    if hasattr(ui, "AirShipRollWidthLineEdit"):
        ui.AirShipRollWidthLineEdit.textChanged.connect(AirShipDivideNumberCalculate)
    ui.SphereSewWidthComboBox.currentTextChanged.connect(SphereDivideNumberCalculate)
    ui.AirShipSewWidthComboBox.currentTextChanged.connect(AirShipDivideNumberCalculate)

    # 设置新增缆绳配件的默认值
    # 球体页面默认值
    if hasattr(ui, "SpherePullPointWeightLineEdit"):
        ui.SpherePullPointWeightLineEdit.setText("0.1")  # 拉点克重默认0.1Kg
    if hasattr(ui, "SpherePullPointLineEdit"):
        ui.SpherePullPointLineEdit.setText("64")  # 系留拉点数量默认64个（= 2 × 系留支绳1 32 根）
    if hasattr(ui, "SphereMoorPullPointLineEdit"):
        ui.SphereMoorPullPointLineEdit.setText("64")  # 锚泊拉点数量默认64个（= 2 × 锚泊支绳1 32 根）
        ui.SphereMoorPullPointWeightLineEdit.setText("0.1")
    # 锚泊支绳1
    if hasattr(ui, "SphereMoorRope1WeightLineEdit"):
        ui.SphereMoorRope1WeightLineEdit.setText("0.005")  # 支绳1克重默认0.005
    if hasattr(ui, "SphereMoorRope1LengthLineEdit"):
        ui.SphereMoorRope1LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereMoorRope1CountLineEdit"):
        ui.SphereMoorRope1CountLineEdit.setText("32")  # 支绳1数量默认32
    # 锚泊支绳2
    if hasattr(ui, "SphereMoorRope2WeightLineEdit"):
        ui.SphereMoorRope2WeightLineEdit.setText("0.01")  # 支绳2克重默认0.01
    if hasattr(ui, "SphereMoorRope2LengthLineEdit"):
        ui.SphereMoorRope2LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereMoorRope2CountLineEdit"):
        ui.SphereMoorRope2CountLineEdit.setText("16")  # 支绳2数量默认16
    # 锚泊支绳3
    if hasattr(ui, "SphereMoorRope3WeightLineEdit"):
        ui.SphereMoorRope3WeightLineEdit.setText("0.023")  # 支绳3克重默认0.023
    if hasattr(ui, "SphereMoorRope3LengthLineEdit"):
        ui.SphereMoorRope3LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereMoorRope3CountLineEdit"):
        ui.SphereMoorRope3CountLineEdit.setText("8")  # 支绳3数量默认8
    # 锚泊主绳
    if hasattr(ui, "SphereMoorMainRopeWeightLineEdit"):
        ui.SphereMoorMainRopeWeightLineEdit.setText("0.035")  # 主绳克重默认0.035
    if hasattr(ui, "SphereMoorMainRopeLengthLineEdit"):
        ui.SphereMoorMainRopeLengthLineEdit.setText("15")  # 主绳长度默认15m
    if hasattr(ui, "SphereMoorMainRopeCountLineEdit"):
        ui.SphereMoorMainRopeCountLineEdit.setText("8")  # 主绳数量默认8
    # 系留支绳1
    if hasattr(ui, "SphereTetherRope1WeightLineEdit"):
        ui.SphereTetherRope1WeightLineEdit.setText("0.005")  # 支绳1克重默认0.005
    if hasattr(ui, "SphereTetherRope1LengthLineEdit"):
        ui.SphereTetherRope1LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereTetherRope1CountLineEdit"):
        ui.SphereTetherRope1CountLineEdit.setText("32")  # 支绳1数量默认32
    # 系留支绳2
    if hasattr(ui, "SphereTetherRope2WeightLineEdit"):
        ui.SphereTetherRope2WeightLineEdit.setText("0.01")  # 支绳2克重默认0.01
    if hasattr(ui, "SphereTetherRope2LengthLineEdit"):
        ui.SphereTetherRope2LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereTetherRope2CountLineEdit"):
        ui.SphereTetherRope2CountLineEdit.setText("16")  # 支绳2数量默认16
    # 系留支绳3
    if hasattr(ui, "SphereTetherRope3WeightLineEdit"):
        ui.SphereTetherRope3WeightLineEdit.setText("0.023")  # 支绳3克重默认0.023
    if hasattr(ui, "SphereTetherRope3LengthLineEdit"):
        ui.SphereTetherRope3LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "SphereTetherRope3CountLineEdit"):
        ui.SphereTetherRope3CountLineEdit.setText("8")  # 支绳3数量默认8
    
    # 飞艇页面默认值
    if hasattr(ui, "AirShipPullPointWeightLineEdit"):
        ui.AirShipPullPointWeightLineEdit.setText("0.1")  # 拉点克重默认0.1Kg
    if hasattr(ui, "AirShipPullPointLineEdit"):
        ui.AirShipPullPointLineEdit.setText("64")  # 系留拉点数量默认64个（= 2 × 系留支绳1 32 根）
    if hasattr(ui, "AirShipMoorPullPointLineEdit"):
        ui.AirShipMoorPullPointLineEdit.setText("64")  # 锚泊拉点数量默认64个（= 2 × 锚泊支绳1 32 根）
        ui.AirShipMoorPullPointWeightLineEdit.setText("0.1")
    if hasattr(ui, "AirShipNosePullPointLineEdit"):
        ui.AirShipNosePullPointLineEdit.setText("8")  # 头锥拉点数量默认8个（可输入）
        ui.AirShipNosePullPointWeightLineEdit.setText("0.1")
    if hasattr(ui, "AirShipNoseRopeCountLineEdit"):
        ui.AirShipNoseRopeWeightLineEdit.setText("0.01")
        ui.AirShipNoseRopeLengthLineEdit.setText("2")
        ui.AirShipNoseRopeCountLineEdit.setText("8")  # 头锥拉绳数量默认8根（对应8个头锥拉点）
    # 锚泊支绳1
    if hasattr(ui, "AirShipMoorRope1WeightLineEdit"):
        ui.AirShipMoorRope1WeightLineEdit.setText("0.005")  # 支绳1克重默认0.005
    if hasattr(ui, "AirShipMoorRope1LengthLineEdit"):
        ui.AirShipMoorRope1LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipMoorRope1CountLineEdit"):
        ui.AirShipMoorRope1CountLineEdit.setText("32")  # 支绳1数量默认32
    # 锚泊支绳2
    if hasattr(ui, "AirShipMoorRope2WeightLineEdit"):
        ui.AirShipMoorRope2WeightLineEdit.setText("0.01")  # 支绳2克重默认0.01
    if hasattr(ui, "AirShipMoorRope2LengthLineEdit"):
        ui.AirShipMoorRope2LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipMoorRope2CountLineEdit"):
        ui.AirShipMoorRope2CountLineEdit.setText("16")  # 支绳2数量默认16
    # 锚泊支绳3
    if hasattr(ui, "AirShipMoorRope3WeightLineEdit"):
        ui.AirShipMoorRope3WeightLineEdit.setText("0.023")  # 支绳3克重默认0.023
    if hasattr(ui, "AirShipMoorRope3LengthLineEdit"):
        ui.AirShipMoorRope3LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipMoorRope3CountLineEdit"):
        ui.AirShipMoorRope3CountLineEdit.setText("8")  # 支绳3数量默认8
    # 锚泊主绳
    if hasattr(ui, "AirShipMoorMainRopeWeightLineEdit"):
        ui.AirShipMoorMainRopeWeightLineEdit.setText("0.035")  # 主绳克重默认0.035
    if hasattr(ui, "AirShipMoorMainRopeLengthLineEdit"):
        ui.AirShipMoorMainRopeLengthLineEdit.setText("15")  # 主绳长度默认15m
    if hasattr(ui, "AirShipMoorMainRopeCountLineEdit"):
        ui.AirShipMoorMainRopeCountLineEdit.setText("8")  # 主绳数量默认8
    # 系留支绳1
    if hasattr(ui, "AirShipTetherRope1WeightLineEdit"):
        ui.AirShipTetherRope1WeightLineEdit.setText("0.005")  # 支绳1克重默认0.005
    if hasattr(ui, "AirShipTetherRope1LengthLineEdit"):
        ui.AirShipTetherRope1LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipTetherRope1CountLineEdit"):
        ui.AirShipTetherRope1CountLineEdit.setText("32")  # 支绳1数量默认32
    # 系留支绳2
    if hasattr(ui, "AirShipTetherRope2WeightLineEdit"):
        ui.AirShipTetherRope2WeightLineEdit.setText("0.01")  # 支绳2克重默认0.01
    if hasattr(ui, "AirShipTetherRope2LengthLineEdit"):
        ui.AirShipTetherRope2LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipTetherRope2CountLineEdit"):
        ui.AirShipTetherRope2CountLineEdit.setText("16")  # 支绳2数量默认16
    # 系留支绳3
    if hasattr(ui, "AirShipTetherRope3WeightLineEdit"):
        ui.AirShipTetherRope3WeightLineEdit.setText("0.023")  # 支绳3克重默认0.023
    if hasattr(ui, "AirShipTetherRope3LengthLineEdit"):
        ui.AirShipTetherRope3LengthLineEdit.setText("4")  # 支绳长度默认4m
    if hasattr(ui, "AirShipTetherRope3CountLineEdit"):
        ui.AirShipTetherRope3CountLineEdit.setText("8")  # 支绳3数量默认8

    # 拉点与绳组默认勾选启用（勾选 = 计重并参与载荷校核；取消勾选 = 不使用该级绳，自动跳过）
    for _prefix in ("Sphere", "AirShip"):
        for _name in ("PullPoint", "TetherRope1", "TetherRope2", "TetherRope3",
                      "MoorPullPoint", "MoorRope1", "MoorRope2", "MoorRope3", "MoorMainRope",
                      "NosePullPoint", "NoseRope"):
            _cb = getattr(ui, f"checkBox_{_prefix}{_name}Enable", None)
            if _cb is not None:
                _cb.setChecked(True)

    # 所有带勾选框的行：仅勾选后允许编辑，未勾选时整行（含关联的规格/额定拉力行）置灰禁用
    def bind_checkbox_row_states():
        def find_row_layout(layout, target):
            if layout is None or target is None:
                return None
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item is None:
                    continue
                if item.widget() is target:
                    return layout
                sub = item.layout()
                if sub is not None:
                    res = find_row_layout(sub, target)
                    if res is not None:
                        return res
                w = item.widget()
                if w is not None:
                    inner = w.widget() if isinstance(w, QtWidgets.QScrollArea) else None
                    if inner is not None and inner.layout() is not None:
                        res = find_row_layout(inner.layout(), target)
                        if res is not None:
                            return res
                    if w.layout() is not None:
                        res = find_row_layout(w.layout(), target)
                        if res is not None:
                            return res
            return None

        def bind_one(page_layout, checkbox, companion_widgets=()):
            if checkbox is None:
                return
            targets = []
            row_layout = find_row_layout(page_layout, checkbox)
            if row_layout is not None:
                for i in range(row_layout.count()):
                    w = row_layout.itemAt(i).widget()
                    if w is not None and w is not checkbox:
                        targets.append(w)
            for companion in companion_widgets:
                comp_layout = find_row_layout(page_layout, companion)
                if comp_layout is not None:
                    for i in range(comp_layout.count()):
                        w = comp_layout.itemAt(i).widget()
                        if w is not None and w is not checkbox and w not in targets:
                            targets.append(w)
            for w in targets:
                if isinstance(w, QLineEdit):
                    ss = w.styleSheet() or ""
                    if "background-color: rgb(83, 209, 255)" in ss and ":enabled" not in ss:
                        w.setStyleSheet("QLineEdit:enabled { background-color: rgb(83, 209, 255); }")

            def sync(checked, widgets=targets):
                enabled = bool(checked)
                for w in widgets:
                    w.setEnabled(enabled)

            checkbox.toggled.connect(sync)
            sync(checkbox.isChecked())

        all_equip = ["NetBag", "RotateConnector", "ForceSensor", "Platform", "AirFan", "SafetyValve",
                     "EscapeValve", "PowerBoard", "WindMeter", "ControlBox", "InflationPort",
                     "ObservationWindow", "Transformer", "NoseCone"]
        pull_companions = {
            "PullPoint": "PullRatingLineEdit",
            "MoorPullPoint": "MoorPullRatingLineEdit",
            "NosePullPoint": "NosePullRatingLineEdit",
        }
        all_ropes = ("TetherRope1", "TetherRope2", "TetherRope3",
                     "MoorRope1", "MoorRope2", "MoorRope3", "MoorMainRope", "NoseRope")

        for _prefix, _page in (("Sphere", ui.SpherePage), ("AirShip", ui.AirshipPage)):
            page_layout = _page.layout()
            for _eq in all_equip:
                cb_eq = getattr(ui, f"{_prefix}{_eq}CheckBox", None)
                if cb_eq is not None:
                    # 有效载荷/机载设备默认全部勾选（飞艇不设网兜，NetBag 始终不勾选）
                    cb_eq.setChecked(not (_prefix == "AirShip" and _eq == "NetBag"))
                bind_one(page_layout, cb_eq)
            for _pull, _rating in pull_companions.items():
                comp = getattr(ui, f"{_prefix}{_rating}", None)
                bind_one(page_layout, getattr(ui, f"checkBox_{_prefix}{_pull}Enable", None),
                         (comp,) if comp is not None else ())
            for _rope in all_ropes:
                comp = getattr(ui, f"{_prefix}{_rope}BreakLineEdit", None)
                bind_one(page_layout, getattr(ui, f"checkBox_{_prefix}{_rope}Enable", None),
                         (comp,) if comp is not None else ())

    bind_checkbox_row_states()

#endregion
    
    # 实时计算事件绑定
    equipment_names = ["NetBag", "RotateConnector", "ForceSensor", "Platform", "AirFan", "SafetyValve",
                       "EscapeValve", "PowerBoard", "WindMeter", "ControlBox", "InflationPort", "ObservationWindow"]
    rope_names = ["MoorRope1", "MoorRope2", "MoorRope3", "MoorMainRope", "TetherRope1", "TetherRope2", "TetherRope3"]
    common_inputs = ["FilmUnitWeight", "AuxiliaryFilmUnitWeight", "CableDiameter", "WindPressure", "CustomerLoad",
                     "TargetHeight", "CableUnitWeight", "Altitude", "OtherWeight", "AuxiliaryAirbagRatio",
                     "HeliumLeakageRate", "StayDays", "GroundTemperature", "TempDiff", "GasTemperature",
                     "DragCoefficient", "GasPurity", "PullPointWeight", "PullPoint"]
    # 这些输入变化后副气囊比例恢复自动推荐
    aux_reset_inputs = ["GroundTemperature", "TempDiff", "FillTemperature", "GasTemperature", "TargetHeight", "Altitude",
                        "FillFraction", "FillEndTarget", "AuxMargin"]

    def connect_once(widget, signal_name, slot):
        """界面布局模块创建的控件已自行绑定重算，这里只绑定 ui_form 原有控件。"""
        if widget is not None and not widget.property("autoBound"):
            getattr(widget, signal_name).connect(slot)

    for prefix, recalc, reset_aux, manual_aux, manual_size, finish_size, shape_inputs in (
        ("Sphere", SphereCalculateRealTime, ResetSphereAuxRatioMode, SphereAuxRatioManualEdit,
         SphereSizeManualEdit, SphereSizeEditingFinished, ["Diameter", "Ratio"]),
        ("AirShip", AirShipCalculateRealTime, ResetAirShipAuxRatioMode, AirShipAuxRatioManualEdit,
         AirShipSizeManualEdit, AirShipSizeEditingFinished, ["Length", "DLRatio", "CenterRatio"]),
    ):
        rope_inputs = [f"{rope}{part}" for rope in rope_names for part in ("Weight", "Length", "Count")]
        for name in shape_inputs + common_inputs + equipment_names + rope_inputs:
            connect_once(getattr(ui, f"{prefix}{name}LineEdit", None), "textChanged", recalc)
        for name in ["PullPoint"] + rope_names:
            getattr(ui, f"checkBox_{prefix}{name}Enable").stateChanged.connect(recalc)
        for name in ("DivideNumber", "SewWidth", "GasType"):
            connect_once(getattr(ui, f"{prefix}{name}ComboBox"), "currentTextChanged", recalc)
        for name in aux_reset_inputs:
            widget = getattr(ui, f"{prefix}{name}LineEdit", None)
            if widget is not None:
                widget.textChanged.connect(reset_aux)
        getattr(ui, f"{prefix}AuxiliaryAirbagRatioLineEdit").textChanged.connect(manual_aux)
        size_widget = getattr(ui, f"{prefix}{shape_inputs[0]}LineEdit", None)
        if size_widget is not None:
            size_widget.textChanged.connect(manual_size)
            size_widget.editingFinished.connect(finish_size)

    for name in ("PocketSailAreaRatio", "PocketSailMaterial", "PocketSailLiftCoeff", "WingSailAreaRatio",
                 "WingSailMaterial", "WingSailRodLength", "WingSailRodUnitWeight", "WingSailLiftCoeff"):
        getattr(ui, f"{name}LineEdit").textChanged.connect(SphereCalculateRealTime)
    
    # 再次强制设置查询页面按钮间隔（因为apply_zebra_stripes可能会重置间隔）
    def fix_query_buttons_spacing(ui):
        manage_button_names = [
            'WindAddPushButton', 'WindDeletedPushButton', 'WindUpdatePushButton',
            'FilmAddPushButton', 'FilmDeletePushButton', 'FilmUpDataPushButton',
            'CableAddPushButton', 'CableDeletePushButton', 'CableUpDataPushButton',
            'TubeAddPushButton', 'TubeDeletePushButton', 'TubeUpDataPushButton'
        ]
        
        # Helper to find layout containing widget
        def find_layout_containing_widget(layout, widget):
            if not layout: return None
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item.widget() == widget:
                    return layout
                if item.layout():
                    res = find_layout_containing_widget(item.layout(), widget)
                    if res: return res
            return None

        processed_layouts = set()
        for name in manage_button_names:
            if hasattr(ui, name):
                btn = getattr(ui, name)
                parent = btn.parentWidget()
                if parent and parent.layout():
                    target_layout = find_layout_containing_widget(parent.layout(), btn)
                    if target_layout and isinstance(target_layout, QHBoxLayout):
                        if target_layout not in processed_layouts:
                            target_layout.setSpacing(30)
                            processed_layouts.add(target_layout)
    
    fix_query_buttons_spacing(ui)

    # 自动调整窗口大小的功能已移除，以保持用户拖动的窗口尺寸
    # def on_tab_changed(index):
    #     ...
    
    # ui.tabWidget.currentChanged.connect(on_tab_changed)
    
    # 初始化时也执行一次，确保初始状态正确
    # on_tab_changed(ui.tabWidget.currentIndex())

    # 膜材/缆绳参数一改，原来记录的出处即失效
    for prefix in ("Sphere", "AirShip"):
        for source_name, fields in (("FilmSource", ("FilmUnitWeight", "FilmStrength")),
                                    ("CableSource", ("CableUnitWeight", "CableDiameter", "CableBreakingForce"))):
            source_widget = getattr(ui, f"{prefix}{source_name}LineEdit", None)
            for field_name in fields:
                if source_widget is not None:
                    getattr(ui, f"{prefix}{field_name}LineEdit").textChanged.connect(
                        lambda _text, w=source_widget: w.clear())

    for table, manager, name, refresh in (
            (ui.FilmTableView, manageFilm, 'FilmTable', ManageQueryFilm),
            (ui.CableTableView, manageCable, 'CableTable', ManageQueryCable),
            (ui.TubeTableView, manageTube, 'TubeTable', ManageQueryTube)):
        table_tools.attach_provenance(table, manager.conn, name, refresh)
    for table in (ui.WindTableView, ui.FilmTableView, ui.CableTableView, ui.TubeTableView):
        table_tools.attach(table)

    from design_studio import setup_design_studio
    studio = setup_design_studio(ui, MainWindow, open_drag_dialog)
    studio.set_dark(get_theme_style() == DARK_THEME)

    SphereCalculate()
    AirShipCalculate()
    SphereDivideNumberCalculate()
    AirShipDivideNumberCalculate()
    studio.refresh_from_controller("Sphere")

    MainWindow.resize(MainWindow.width, MainWindow.height)
    studio.restore_workspace_state()
    if i18n.get_lang() == "en":
        set_language("en")
    else:
        studio.refresh_from_controller(studio.active_prefix)
    from project_files import ProjectManager
    studio.project = ProjectManager(ui, MainWindow, studio._schemes)
    MainWindow.show()
    QTimer.singleShot(0, studio.project.offer_recovery)
    sys.exit(app.exec_())
#endregion

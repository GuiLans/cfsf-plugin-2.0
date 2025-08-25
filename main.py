import json
import os
import aiohttp
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
import asyncio
from urllib.parse import urlencode

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api import logger, AstrBotConfig
import astrbot.api.message_components as Comp
from astrbot.core.utils.session_waiter import session_waiter, SessionController

@register("checkin", "YourName", "签到插件 - 支持账号绑定和每日签到奖励", "1.0.0")
class CheckinPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.data_dir = os.path.join("data", "checkin_plugin")
        self.user_data_file = os.path.join(self.data_dir, "users.json")
        self.checkin_data_file = os.path.join(self.data_dir, "checkins.json")
        
        # 确保数据目录存在
        os.makedirs(self.data_dir, exist_ok=True)
        
        # 初始化数据文件
        self.user_data = self._load_json(self.user_data_file, {})
        self.checkin_data = self._load_json(self.checkin_data_file, {})

    def _load_json(self, filepath: str, default: Any) -> Any:
        """加载JSON文件"""
        try:
            if os.path.exists(filepath):
                with open(filepath, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.error(f"加载文件失败 {filepath}: {e}")
        return default

    def _save_json(self, filepath: str, data: Any):
        """保存JSON文件"""
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存文件失败 {filepath}: {e}")

    async def _verify_account(self, username: str, password: str) -> Dict[str, Any]:
        """验证账号密码"""
        try:
            params = {'user': username, 'pass': password}
            url = f"http://c.rampage-network.top:80/index/AjaxLoginS?{urlencode(params)}"
            
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        result = await response.json()
                        return result
                    else:
                        return {"code": 500, "msg": "网络请求失败"}
        except Exception as e:
            logger.error(f"验证账号失败: {e}")
            return {"code": 500, "msg": f"验证失败: {str(e)}"}

    async def _add_reward(self, usn: str, amount: int) -> bool:
        """给用户增加奖励"""
        try:
            # 这里需要实现管理员权限的API调用
            # 由于提供的API需要管理员权限，这里暂时返回True模拟成功
            # 实际实现需要配置管理员cookie等认证信息
            logger.info(f"给用户USN:{usn} 增加 {amount} CF")
            return True
        except Exception as e:
            logger.error(f"增加奖励失败: {e}")
            return False

    @filter.command("签到")
    async def checkin_command(self, event: AstrMessageEvent):
        """签到指令"""
        user_id = event.get_sender_id()
        
        # 检查是否绑定账号
        if user_id not in self.user_data:
            yield event.plain_result("❌ 您还未绑定账号，请私聊我使用 /绑定账号 进行绑定")
            return
        
        # 检查今日是否已签到
        today = datetime.now().strftime("%Y-%m-%d")
        user_checkin = self.checkin_data.get(user_id, {})
        
        if user_checkin.get('last_checkin') == today:
            yield event.plain_result("✅ 您今日已经签到过了！")
            return
        
        # 执行签到
        user_info = self.user_data[user_id]
        usn = user_info['usn']
        
        # 计算奖励
        base_reward = self.config.get('daily_reward', 1000)
        consecutive_days = self._calculate_consecutive_days(user_id)
        bonus_reward = self._get_consecutive_bonus(consecutive_days)
        total_reward = base_reward + bonus_reward
        
        # 发放奖励
        success = await self._add_reward(usn, total_reward)
        
        if success:
            # 更新签到记录
            self.checkin_data[user_id] = {
                'last_checkin': today,
                'consecutive_days': consecutive_days,
                'total_checkins': user_checkin.get('total_checkins', 0) + 1
            }
            self._save_json(self.checkin_data_file, self.checkin_data)
            
            message = f"🎉 签到成功！\n"
            message += f"💰 获得 {base_reward} CF"
            if bonus_reward > 0:
                message += f"\n🔥 连续签到 {consecutive_days} 天，额外获得 {bonus_reward} CF"
            message += f"\n💎 总计获得 {total_reward} CF"
            
            yield event.plain_result(message)
        else:
            yield event.plain_result("❌ 签到失败，请稍后再试或联系管理员")

    def _calculate_consecutive_days(self, user_id: str) -> int:
        """计算连续签到天数"""
        user_checkin = self.checkin_data.get(user_id, {})
        last_checkin = user_checkin.get('last_checkin')
        
        if not last_checkin:
            return 1
        
        last_date = datetime.strptime(last_checkin, "%Y-%m-%d")
        yesterday = datetime.now() - timedelta(days=1)
        
        if last_date.date() == yesterday.date():
            return user_checkin.get('consecutive_days', 0) + 1
        else:
            return 1

    def _get_consecutive_bonus(self, consecutive_days: int) -> int:
        """获取连续签到奖励"""
        consecutive_rewards = self.config.get('consecutive_rewards', {})
        bonus = 0
        
        if consecutive_days >= 30:
            bonus = consecutive_rewards.get('day_30', 10000)
        elif consecutive_days >= 15:
            bonus = consecutive_rewards.get('day_15', 5000)
        elif consecutive_days >= 7:
            bonus = consecutive_rewards.get('day_7', 2000)
        elif consecutive_days >= 3:
            bonus = consecutive_rewards.get('day_3', 500)
        
        return bonus

    @filter.command("绑定账号")
    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE)
    async def bind_account(self, event: AstrMessageEvent):
        """绑定账号指令 - 仅私聊可用"""
        user_id = event.get_sender_id()
        
        if user_id in self.user_data:
            user_info = self.user_data[user_id]
            yield event.plain_result(f"✅ 您已绑定账号: {user_info['username']}")
            return
        
        yield event.plain_result("🔗 请按以下格式发送您的账号信息：\n账号 密码\n例如：myuser mypass123")
        
        @session_waiter(timeout=60, record_history_chains=False)
        async def bind_waiter(controller: SessionController, event: AstrMessageEvent):
            message = event.message_str.strip()
            
            if message == "取消":
                await event.send(event.plain_result("❌ 已取消绑定"))
                controller.stop()
                return
            
            parts = message.split()
            if len(parts) != 2:
                await event.send(event.plain_result("❌ 格式错误！请按 '账号 密码' 的格式发送，或发送 '取消' 退出"))
                return
            
            username, password = parts
            await event.send(event.plain_result("🔄 正在验证账号..."))
            
            # 验证账号
            result = await self._verify_account(username, password)
            
            if result.get('code') == 200:
                # 绑定成功
                self.user_data[user_id] = {
                    'username': username,
                    'usn': result['data']['USN'],
                    'status': result['data']['status'],
                    'bind_time': datetime.now().isoformat()
                }
                self._save_json(self.user_data_file, self.user_data)
                
                await event.send(event.plain_result(f"🎉 绑定成功！\n账号: {username}\nUSN: {result['data']['USN']}"))
                controller.stop()
            else:
                await event.send(event.plain_result(f"❌ 绑定失败: {result.get('msg', '未知错误')}"))
                controller.keep(timeout=60, reset_timeout=True)
        
        try:
            await bind_waiter(event)
        except TimeoutError:
            yield event.plain_result("⏱️ 绑定超时，请重新使用 /绑定账号 指令")

    @filter.command("解绑账号")
    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE)
    async def unbind_account(self, event: AstrMessageEvent):
        """解绑账号指令 - 仅私聊可用"""
        user_id = event.get_sender_id()
        
        if user_id not in self.user_data:
            yield event.plain_result("❌ 您还未绑定任何账号")
            return
        
        user_info = self.user_data[user_id]
        del self.user_data[user_id]
        
        # 清除签到记录
        if user_id in self.checkin_data:
            del self.checkin_data[user_id]
            self._save_json(self.checkin_data_file, self.checkin_data)
        
        self._save_json(self.user_data_file, self.user_data)
        yield event.plain_result(f"✅ 已解绑账号: {user_info['username']}")

    @filter.command("签到信息")
    async def checkin_info(self, event: AstrMessageEvent):
        """查看签到信息"""
        user_id = event.get_sender_id()
        
        if user_id not in self.user_data:
            yield event.plain_result("❌ 您还未绑定账号，请私聊使用 /绑定账号")
            return
        
        user_info = self.user_data[user_id]
        user_checkin = self.checkin_data.get(user_id, {})
        
        message = f"📊 签到信息\n"
        message += f"账号: {user_info['username']}\n"
        message += f"总签到次数: {user_checkin.get('total_checkins', 0)}\n"
        message += f"连续签到: {user_checkin.get('consecutive_days', 0)} 天\n"
        message += f"上次签到: {user_checkin.get('last_checkin', '从未签到')}\n"
        
        # 显示今日是否已签到
        today = datetime.now().strftime("%Y-%m-%d")
        if user_checkin.get('last_checkin') == today:
            message += "✅ 今日已签到"
        else:
            message += "⏳ 今日未签到"
        
        yield event.plain_result(message)

    @filter.command("设置签到奖励")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def set_reward(self, event: AstrMessageEvent, reward: int):
        """设置每日签到奖励 - 仅管理员可用"""
        if reward < 0:
            yield event.plain_result("❌ 奖励数量不能为负数")
            return
        
        self.config['daily_reward'] = reward
        self.config.save_config()
        yield event.plain_result(f"✅ 每日签到奖励已设置为: {reward} CF")

    @filter.command_group("连续奖励")
    @filter.permission_type(filter.PermissionType.ADMIN)
    def consecutive_reward_group(self):
        """连续签到奖励管理 - 仅管理员可用"""
        pass

    @consecutive_reward_group.command("设置")
    async def set_consecutive_reward(self, event: AstrMessageEvent, days: int, reward: int):
        """设置连续签到奖励"""
        if days <= 0 or reward < 0:
            yield event.plain_result("❌ 天数和奖励必须为正数")
            return
        
        day_key = f"day_{days}"
        if 'consecutive_rewards' not in self.config:
            self.config['consecutive_rewards'] = {}
        
        self.config['consecutive_rewards'][day_key] = reward
        self.config.save_config()
        yield event.plain_result(f"✅ 连续签到 {days} 天奖励已设置为: {reward} CF")

    @consecutive_reward_group.command("查看")
    async def view_consecutive_rewards(self, event: AstrMessageEvent):
        """查看连续签到奖励配置"""
        consecutive_rewards = self.config.get('consecutive_rewards', {})
        
        if not consecutive_rewards:
            yield event.plain_result("❌ 暂无连续签到奖励配置")
            return
        
        message = "🔥 连续签到奖励配置:\n"
        for key, reward in sorted(consecutive_rewards.items()):
            days = key.replace('day_', '')
            message += f"连续 {days} 天: {reward} CF\n"
        
        yield event.plain_result(message)

    @filter.command("签到帮助")
    async def help_command(self, event: AstrMessageEvent):
        """显示帮助信息"""
        help_text = """
📖 签到插件使用说明:

🔗 账号管理 (私聊使用):
• /绑定账号 - 绑定游戏账号
• /解绑账号 - 解绑游戏账号

✅ 签到功能:
• /签到 - 每日签到获取奖励
• /签到信息 - 查看签到统计

🎁 奖励说明:
• 每日签到获得基础奖励
• 连续签到获得额外奖励
• 连续天数越多奖励越丰厚

⚡ 管理员指令:
• /设置签到奖励 <数量> - 设置每日奖励
• /连续奖励 设置 <天数> <奖励> - 设置连续奖励
• /连续奖励 查看 - 查看奖励配置
        """
        yield event.plain_result(help_text)

    async def terminate(self):
        """插件卸载时的清理工作"""
        logger.info("签到插件已卸载")

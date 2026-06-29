"""任务验证和提示词处理服务"""

import logging
from typing import Tuple

logger = logging.getLogger(__name__)


def is_valid_ppt_request(prompt: str, has_files: bool = False) -> Tuple[bool, str]:
    """判断用户输入是否是有效的PPT生成请求。
    
    【严格模式】必须包含PPT相关关键词才能通过验证。
    
    Returns:
        tuple[bool, str]: (是否有效, 错误信息)
    """
    prompt_stripped = prompt.strip()
    
    # 如果有文件上传，即使prompt很简单也允许（文件可能包含主题）
    if has_files:
        return True, ""
    
    # 检查是否为空
    if not prompt_stripped:
        return False, "👋 我只能够帮你生成PPT哦，其他问题暂时无法解答。你可以这样和我说：\n• 制作一个关于AI技术的演示文稿\n• 生成介绍产品特性的幻灯片\n• 创建一个工作汇报PPT\n• 根据上传的文档生成一份PPT"
    
    # ═══════════════════════════════════════════════════════════════
    # 【严格检查1】必须包含PPT相关关键词
    # ═══════════════════════════════════════════════════════════════
    ppt_keywords = [
        'ppt', 'PPT', '演示文稿', '幻灯片', '汇报', '演讲', '展示',
        'presentation', 'slide', 'deck', 'powerpoint',
        '做ppt', '制作ppt', '生成ppt', '创建ppt',
        '做个ppt', '来个ppt', '搞个ppt',
    ]
    
    prompt_lower = prompt_stripped.lower()
    has_ppt_keyword = any(keyword in prompt_lower for keyword in ppt_keywords)
    
    if not has_ppt_keyword:
        return False, "🤔 我只能够帮你生成PPT哦，其他问题暂时无法解答。你可以这样和我说：\n• 制作一个关于AI技术的演示文稿\n• 生成介绍产品特性的幻灯片\n• 创建一个工作汇报PPT\n• 根据上传的文档生成一份PPT"
    
    # ═══════════════════════════════════════════════════════════════
    # 【严格检查2】检查是否是纯粹的问候语或闲聊
    # ═══════════════════════════════════════════════════════════════
    common_greetings = [
        '你好', '您好', 'hello', 'hi', 'hey', '嗨',
        '在吗', '在不在', '有人吗',
        '谢谢', '感谢', 'thanks', 'thank you',
        '再见', '拜拜', 'bye', '再会',
        '好的', '知道了', 'ok', 'okay',
        '哈哈', '嘿嘿', '呵呵', '嗯嗯', '嗯哪',
    ]
    
    for greeting in common_greetings:
        if prompt_lower == greeting or prompt_lower == greeting + '。' or prompt_lower == greeting + '！' or prompt_lower == greeting + '!':
            return False, "👋 我只能够帮你生成PPT哦，其他问题暂时无法解答。你可以这样和我说：\n• 制作一个关于AI技术的演示文稿\n• 生成介绍产品特性的幻灯片\n• 创建一个工作汇报PPT\n• 根据上传的文档生成一份PPT"
    
    # ═══════════════════════════════════════════════════════════════
    # 【严格检查3】检查是否只是简单的PPT动作词，没有实际主题
    # ═══════════════════════════════════════════════════════════════
    ppt_action_only = [
        '生成ppt', '做ppt', '制作ppt', '创建ppt',
        'generate ppt', 'make ppt', 'create ppt',
        '生成演示文稿', '做演示文稿', '制作演示文稿',
        '生成幻灯片', '做幻灯片', '制作幻灯片',
        '做个ppt', '来个ppt', '搞个ppt',
        'ppt', 'PPT',  # 单独一个PPT不算
    ]
    
    for action in ppt_action_only:
        if prompt_lower == action.lower() or prompt_lower == action.lower() + '。' or prompt_lower == action.lower() + '!' or prompt_lower == action.lower() + '！':
            return False, "📝 请提供PPT的具体主题\n\n例如：\n• 制作一个关于AI技术的演示文稿\n• 生成介绍产品特性的幻灯片\n• 创建一个工作汇报PPT\n• 根据上传的文档生成一份PPT"
    
    # ═══════════════════════════════════════════════════════════════
    # 【严格检查4】移除PPT关键词后，检查剩余内容是否有实际意义
    # ═══════════════════════════════════════════════════════════════
    remaining = prompt_stripped
    for keyword in ppt_keywords:
        remaining = remaining.replace(keyword, '').replace(keyword.lower(), '')
    remaining = remaining.strip().strip('，,。！!的个份一个一些 ')
    
    # 如果移除关键词后剩余内容太少，说明没有主题
    if len(remaining) < 2:
        return False, "📝 请提供PPT的具体主题\n\n例如：\n• 制作一个关于人工智能的PPT\n• 生成介绍产品特性的演示文稿"
    
    return True, ""


def build_enhanced_prompt(prompt: str, page_count: str, template: str) -> str:
    """构建增强提示词，根据页数和模板选择动态拼接。
    
    Args:
        prompt: 用户原始提示词
        page_count: 页数（"auto" 或数字）
        template: 模板类型（"ai", "bocomm", "party"）
        
    Returns:
        增强后的提示词
    """
    # 判断是否为自动页数
    is_auto_pages = (page_count == "auto" or page_count == "Auto" or page_count == "")
    
    if is_auto_pages:
        # 自动页数：不指定具体页数，让 agent 根据内容自动决定，但不超过15页
        enhanced_prompt = f"""【重要要求】请严格按照以下要求生成PPT：
        
1. 页数要求：请自动决定合适的页数，最多不超过15页
2. 进行页面规划时强制执行以下高密度内容规则：要求每页信息饱满均衡，内容结构紧凑合理，不允许页面空洞松散，不允许生成太多页数
3. 项目存放：项目目录必须存放到/app/projects/下
4. 可按需组合版式模式，增加排版布局的丰富性
5. 为避免排版过于单调，建议结合内容适量使用图表

【用户需求】
{prompt}"""
    else:
        # 指定页数：验证并转换为整数
        try:
            page_num = int(page_count)
            if page_num < 1 or page_num > 30:
                raise ValueError("页数必须在1-30之间")
        except ValueError as e:
            raise ValueError(f"页数必须是数字或'auto'：{e}")
        
        enhanced_prompt = f"""【重要要求】请严格按照以下要求生成PPT：

1. 页数要求：必须生成恰好{page_num}页PPT（不能多也不能少）。进行页面规划时强制执行以下高密度内容规则：要求每页信息饱满均衡，内容结构紧凑合理，不允许页面空洞松散。
2. 项目存放：项目目录必须存放到/app/projects/下
3. 可按需组合版式模式，增加排版布局的丰富性
4. 为避免排版过于单调，建议结合内容适量使用图表
【用户需求】
{prompt}"""
    
    # 添加模板特定说明（英文+中文）
    if template == 'bocomm':
        enhanced_prompt += "\n\n【模板要求】使用交通银行模板。(Bank Of Communications Template)"
    elif template == 'v2_bocom':
        enhanced_prompt += "\n\n【模板要求】使用银行营销宣讲模板。(Bank Marketing Presentation Template)"
    elif template == 'v3_bocom':
        enhanced_prompt += "\n\n【模板要求】使用银行内部培训模板。(Bank Internal Training Template)"
    elif template == 'v4_bocom':
        enhanced_prompt += "\n\n【模板要求】使用银行项目方案模板。(Bank Project Proposal Template)"
    elif template == 'v5_bocom':
        enhanced_prompt += "\n\n【模板要求】使用银行数据经营模板。(Bank Data Management Template)"
    elif template == 'party':
        enhanced_prompt += "\n\n【模板要求】使用银行党建模板。(Bank Party Building Template)"
    
    return enhanced_prompt
# -*- coding: utf-8 -*-

from odoo import models, fields, api

class ProductCategory(models.Model):
    _inherit = 'product.category'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)